# --- FILE: src/services/study_room.py ---
"""
Joint review and a lesson with a coach (task 17.3). The room lives in Redis (TTL ROOM_TTL_S, extended on every
change): the host changes the board (position, moves, arrows, highlights, a "ghost" piece), asks a question (a move or a choice
of options, with a timer); participants poll the state once a second (if the version has not changed - the reply is empty),
write in the chat and answer the question. Texts in the room are human input (chat, the host's question), there are no
interface strings here. An answer is never text: a choice's index or a legal UCI move on the room's board
(_answer_fits, task 39.62), otherwise study_bad_answer.

Data: the Redis key study:<code> (room JSON) and the hash study:<code>:seen (who polled when), nothing is written to the
database. Every change is one WATCH/MULTI on the room (_mutate, task 39.15): a participant's write no longer wipes the
chat line, answer or board change another wrote a moment before, and the once-a-second polls touch only the presence
hash. Errors are study_* codes (src/core/errors.py). Called by src/api/study.py, which also applies kid mode, the
moderator's chat ban, the insult filter and blocks (task 39.92) to the room.

A host keeps at most ROOMS_PER_HOST rooms (task 39.202): the list study:host:<user_id> holds their newest room keys,
and creating one past the cap closes the oldest (redis.keep_latest_owned) - a room per request with no cap let one
account fill Redis.
"""

import asyncio
import json
import random
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Collection

import chess
from redis.exceptions import WatchError

from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db import redis as redis_module

# Lifetime of the room key in Redis, seconds; extended on every write.
ROOM_TTL_S = 6 * 3600
# Most live rooms one host keeps (task 39.202); a new one past it closes the host's oldest.
ROOMS_PER_HOST = 5
# How many of the latest chat messages are kept.
CHAT_KEEP = 50
# Limit on the length of a message and question text, characters.
MAX_TEXT = 300
# The shape of a move answer (task 39.62): from-square, to-square and an optional promotion piece.
UCI_MOVE = re.compile(r"[a-h][1-8][a-h][1-8][qrbn]?")
# Limits on the number of arrows and highlighted squares on the board; the excess is dropped.
MAX_ARROWS = 24
MAX_HIGHLIGHTS = 32
# Limit on the number of answer options in a choice question.
MAX_OPTIONS = 6
# How many participants a room holds at once (task 43.2): a lesson or a class review, not a broadcast. Only a newcomer - a
# name that never polled this room - gets study_room_full while MAX_PARTICIPANTS are present; the host and anyone admitted
# before (a student back from a hidden tab) always get in. A soft cap: two newcomers polling at the same instant may both
# get in (presence is a hash the poll writes, not a transaction), and it guards the poll only - a refused player who knows
# the code can still post one answer or a chat line, which CHAT_KEEP and one-answer-per-player bound.
MAX_PARTICIPANTS = 100
# The most legal moves any chess position has: a move question's list of right answers is never longer (task 39.93).
MAX_CORRECT_MOVES = 218
# Allowed arrow colours and highlight tones; an unknown value is replaced by the first.
COLORS = ("green", "red", "blue", "yellow")
TONES = ("light", "dark")
# A participant counts as present if they polled the state no more than this many seconds ago.
PRESENCE_S = 15
# How many times a change is retried when other writes keep changing the room; then study_busy (never an endless loop).
MUTATE_RETRIES = 40
# A pause before a retry grows with the attempt and is random, so writers that collided do not collide again in lock-step
# (20 participants writing at the same moment all get through - tests/integration/test_study_room_races.py), seconds.
MUTATE_BACKOFF_S = 0.002


def _now() -> float:
    """
    The room's clock in seconds (presence, chat times, the question's deadline): one function, so a test moves time past
    a deadline without waiting (task 39.93, gate 4).
    """
    return time.time()


def _key(code: str) -> str:
    """Redis key of the room by its code."""
    return f"study:{code}"


def _seen_key(code: str) -> str:
    """Redis hash of the room's participants: name -> time of the last poll."""
    return f"study:{code}:seen"


async def _load(code: str) -> JsonObject:
    """Room from Redis; no key (never existed or the TTL expired) - study_room_not_found."""
    raw = await redis_module.redis_client.get(_key(code))
    if not raw:
        raise DomainError("study_room_not_found")
    room: JsonObject = json.loads(raw)
    return room


async def _save(code: str, room: JsonObject) -> None:
    """Writes a new room and sets the TTL."""
    await redis_module.redis_client.set(_key(code), json.dumps(room), ex=ROOM_TTL_S)


async def _mutate(code: str, change: Callable[[JsonObject], None]) -> JsonObject:
    """
    Applies a change to the room in one WATCH/MULTI (task 39.15): read, change, write with the TTL anew; a concurrent
    write retries the change on the fresh room. The old read-then-SET let a write of one participant wipe the chat line,
    answer or board change of another. A DomainError raised by the change leaves the room as it was.
    """
    key = _key(code)
    async with redis_module.redis_client.pipeline(transaction=True) as pipe:
        for attempt in range(MUTATE_RETRIES):
            try:
                await pipe.watch(key)
                raw = await pipe.get(key)
                if not raw:
                    await pipe.unwatch()
                    raise DomainError("study_room_not_found")
                room: JsonObject = json.loads(raw)
                change(room)
                pipe.multi()
                pipe.set(key, json.dumps(room), ex=ROOM_TTL_S)
                await pipe.execute()
                return room
            except WatchError:
                await asyncio.sleep(random.uniform(0, MUTATE_BACKOFF_S * (attempt + 1)))  # noqa: S311 - jitter, not a secret
                continue
            except DomainError:
                await pipe.unwatch()
                raise
    raise DomainError("study_busy")


def _recent(seen: dict[str, str]) -> list[str]:
    """The names of the presence hash that polled within PRESENCE_S."""
    now = _now()
    return sorted(name for name, at in seen.items() if now - float(at) < PRESENCE_S)


async def _present(code: str) -> list[str]:
    """Names of the participants who polled within PRESENCE_S (a separate hash, so presence never rewrites the room)."""
    return _recent(await redis_module.redis_client.hgetall(_seen_key(code)))


def _bump(room: JsonObject) -> None:
    """Increases the state version: poll uses it to see that a participant's data is stale."""
    room["version"] = int(room.get("version", 0)) + 1


def _host(room: JsonObject, user_id: int) -> None:
    """Check that the action is made by the host; otherwise study_host_only."""
    if room["host_id"] != user_id:
        raise DomainError("study_host_only")


# The squares and the pieces a board names (a ghost's piece: colour and kind, "wK").
_SQUARES = frozenset(chess.SQUARE_NAMES)
_PIECES = frozenset(c + p for c in "wb" for p in "KQRBNP")


def _one_of(value: object, allowed: Collection[str]) -> bool:
    """Whether a value the client sent is one of the allowed strings. A list or a dict is not, and is never hashed (task
    39.241: `[] in a_set` raised TypeError - a 500 to anyone with the room code)."""
    return isinstance(value, str) and value in allowed


def _clean_board(state: JsonObject) -> JsonObject:
    """
    Validated board position: FEN (possible by the rules), arrows, highlights, ghost. Every part is rebuilt from the
    fields it may have (task 39.241): a ghost used to be stored as the client sent it - any extra keys, up to the request
    size, went into Redis and to every participant at each version.
    """
    fen = str(state.get("fen", ""))
    try:
        board = chess.Board(fen)
    except ValueError:
        raise DomainError("study_bad_position") from None
    if not board.is_valid():
        raise DomainError("study_bad_position")
    arrows = [{"from": a["from"], "to": a["to"], "color": a["color"] if _one_of(a.get("color"), COLORS) else "green"}
              for a in (state.get("arrows") or [])[:MAX_ARROWS]
              if isinstance(a, dict) and _one_of(a.get("from"), _SQUARES) and _one_of(a.get("to"), _SQUARES)]
    highlights = [{"square": h["square"], "tone": h["tone"] if _one_of(h.get("tone"), TONES) else "light"}
                  for h in (state.get("highlights") or [])[:MAX_HIGHLIGHTS]
                  if isinstance(h, dict) and _one_of(h.get("square"), _SQUARES)]
    sent = state.get("ghost")
    ghost = ({"square": sent["square"], "piece": sent["piece"]}
             if isinstance(sent, dict) and _one_of(sent.get("square"), _SQUARES) and _one_of(sent.get("piece"), _PIECES)
             else None)
    return {"fen": board.fen(), "last_move": str(state.get("last_move") or "")[:5] or None,
            "arrows": arrows, "highlights": highlights, "ghost": ghost}


async def create(host_id: int, username: str) -> JsonObject:
    """New room with the starting position; the code is 8 URL-safe characters. Returns the view for the host."""
    code = secrets.token_urlsafe(6).replace("-", "a").replace("_", "b")[:8]
    room = {"code": code, "host_id": host_id, "host": username, "version": 1, "created_at": _now(),
            "board": {"fen": chess.STARTING_FEN, "last_move": None, "arrows": [], "highlights": [], "ghost": None},
            "chat": [], "question": None, "answers": {}}
    await _save(code, room)
    await redis_module.keep_latest_owned(redis_module.redis_client, f"study:host:{host_id}", _key(code),
                                         ROOMS_PER_HOST, ROOM_TTL_S, companions=(":seen",))
    return view(room, host_id, [])


async def host_of(code: str) -> int:
    """The host's id of a live room (study_room_not_found otherwise) - for the API's block rule before a participant acts."""
    host_id: int = (await _load(code))["host_id"]
    return host_id


def _chat_line(line: JsonObject, user_id: int | None) -> JsonObject:
    """
    A stored chat line as the client sees it: the name, the text, the time and whether the viewer wrote it. from_id is
    for the API's block filter only (src/api/study.py drops it before answering, like host_id).
    """
    return {"from": line["from"], "from_id": line.get("from_id"), "text": line["text"], "at": line["at"],
            "mine": user_id is not None and line.get("from_id") == user_id}


def view(room: JsonObject, user_id: int | None, present: list[str]) -> JsonObject:
    """
    Room state for a participant: board, chat, those present and the question without the correct answer (the answer is
    visible after it is revealed). The host additionally sees the participants' answers. A chat line carries mine
    (the viewer wrote it), so the client offers a report only on the others' lines (task 46.2); its author's id is for
    the API's block filter and never reaches the client.
    """
    question = room.get("question")
    public_question = None
    if question:
        public_question = {k: v for k, v in question.items() if k != "correct"}
        if question.get("revealed"):
            public_question["correct"] = question.get("correct")
    # host_id is for the API's kid rules only (src/api/study.py drops it before answering).
    data = {"code": room["code"], "host": room["host"], "host_id": room["host_id"], "is_host": user_id == room["host_id"],
            "version": room["version"], "board": room["board"], "chat": [_chat_line(line, user_id) for line in room["chat"]],
            "question": public_question,
            "participants": present}
    if user_id == room["host_id"] and question:
        data["answers"] = room.get("answers", {})
        data["question"] = question
    elif user_id is not None and question:
        data["my_answer"] = room.get("answers", {}).get(str(user_id), {}).get("answer")
    return data


async def poll(code: str, user_id: int, username: str, since: int,
               admit: Callable[[int], Awaitable[None]] | None = None) -> JsonObject | None:
    """
    Room state if the version is newer than since (otherwise None); marks the participant as present. A newcomer to a
    room of MAX_PARTICIPANTS present players is refused (study_room_full); the host always gets in. admit(host_id) is
    the API's rule for a participant (a block with the host, task 39.92), run on the room loaded here - one read per
    poll - before the participant is marked present; its refusal also drops them from those present at once.
    """
    room = await _load(code)
    seen = _seen_key(code)
    if admit is not None and user_id != room["host_id"]:
        try:
            await admit(room["host_id"])
        except DomainError:
            await redis_module.redis_client.hdel(seen, username)
            raise
    if user_id != room["host_id"]:
        polled = await redis_module.redis_client.hgetall(seen)
        if username not in polled and len(_recent(polled)) >= MAX_PARTICIPANTS:
            raise DomainError("study_room_full", max=MAX_PARTICIPANTS)
    await redis_module.redis_client.hset(seen, mapping={username: str(_now())})
    await redis_module.redis_client.expire(seen, ROOM_TTL_S)
    if room["version"] <= since and user_id != room["host_id"]:
        return None
    return view(room, user_id, await _present(code))


async def _changed(code: str, user_id: int, change: Callable[[JsonObject], None]) -> JsonObject:
    """Applies the change atomically, bumps the version and returns the view for the author."""
    def apply(room: JsonObject) -> None:
        change(room)
        _bump(room)
    return view(await _mutate(code, apply), user_id, await _present(code))


async def set_board(code: str, user_id: int, state: JsonObject) -> JsonObject:
    """The host replaces the board (validation and cleaning - _clean_board); the version grows."""
    board = _clean_board(state)

    def change(room: JsonObject) -> None:
        _host(room, user_id)
        room["board"] = board
    return await _changed(code, user_id, change)


async def say(code: str, user_id: int, username: str, text: str) -> JsonObject:
    """A chat message in the room; the last CHAT_KEEP messages are stored."""
    message = " ".join(text.split())[:MAX_TEXT]
    if not message:
        raise DomainError("study_empty_message")

    def change(room: JsonObject) -> None:
        line = {"from": username, "from_id": user_id, "text": message, "at": _now()}
        room["chat"] = (room["chat"] + [line])[-CHAT_KEEP:]
    return await _changed(code, user_id, change)


async def said(code: str, user_id: int, username: str, text: str) -> bool:
    """
    Whether this player wrote exactly this text (spaces collapsed, as say() stores it) in the room: a chat line under
    their name or, for the host, the current question - the check behind a report on a study message (task 46.2,
    moderation.report). A room that is gone (TTL) or a malformed code proves nothing: False.
    """
    wanted = " ".join(text.split())
    if not wanted or not code.isalnum():
        return False
    try:
        room = await _load(code)
    except DomainError:
        return False
    if any(line.get("from") == username and line.get("text") == wanted for line in room.get("chat", [])):
        return True
    question = room.get("question") or {}
    return room.get("host_id") == user_id and question.get("prompt") == wanted


async def ask(code: str, user_id: int, question: JsonObject) -> JsonObject:
    """The host's question: kind=move (answer is a move on one's board; correct - a list of UCI moves) or choice (options)."""
    return await _changed(code, user_id, lambda room: _set_question(room, user_id, question))


def _set_question(room: JsonObject, user_id: int, question: JsonObject) -> None:
    """Validates the host's question against the room's board and puts it in the room with empty answers."""
    _host(room, user_id)
    kind = question.get("kind")
    prompt = " ".join(str(question.get("prompt", "")).split())[:MAX_TEXT]
    seconds = max(10, min(int(question.get("seconds") or 60), 600))
    if kind == "choice":
        options = [" ".join(str(o).split())[:80] for o in (question.get("options") or [])][:MAX_OPTIONS]
        correct = question.get("correct")
        if len(options) < 2 or not isinstance(correct, int) or isinstance(correct, bool) or not 0 <= correct < len(options):
            raise DomainError("study_bad_question")
        clean = {"kind": "choice", "options": options, "correct": correct}
    elif kind == "move":
        board = chess.Board(room["board"]["fen"])
        correct = question.get("correct")
        # A list of UCI moves only: a number here used to be iterated and gave a 500 (task 39.93); repeats are kept once.
        if not isinstance(correct, list) or not all(isinstance(m, str) for m in correct):
            raise DomainError("study_bad_question")
        moves = list(dict.fromkeys(correct))
        legal = {m.uci() for m in board.legal_moves}
        if not moves or any(m not in legal for m in moves):
            raise DomainError("study_bad_question")
        clean = {"kind": "move", "correct": moves}
    else:
        raise DomainError("study_bad_question")
    room["question"] = {**clean, "id": secrets.token_hex(4), "prompt": prompt, "deadline": _now() + seconds,
                        "revealed": False}
    room["answers"] = {}


async def answer(code: str, user_id: int, username: str, value: str | int) -> JsonObject:
    """A participant's answer to the host's question: once, while time remains and the answer is not revealed."""
    def change(room: JsonObject) -> None:
        question = room.get("question")
        if not question or question.get("revealed") or _now() > question["deadline"]:
            raise DomainError("study_question_closed")
        if str(user_id) in room["answers"] or user_id == room["host_id"]:
            raise DomainError("study_question_closed")
        if not _answer_fits(room, question, value):
            raise DomainError("study_bad_answer")
        correct = (value in question["correct"]) if question["kind"] == "move" else (value == question["correct"])
        room["answers"][str(user_id)] = {"name": username, "answer": value, "correct": bool(correct), "at": _now()}
    return await _changed(code, user_id, change)


def _answer_fits(room: JsonObject, question: JsonObject, value: str | int) -> bool:
    """
    An answer is a choice's index or a legal move on the room's board in UCI - never free text (cold audit 10.12, task
    39.62: any string of any length used to be stored and shown to the host, who may be a child, past every filter).
    """
    if question["kind"] == "choice":
        return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < len(question.get("options", []))
    if not isinstance(value, str) or not UCI_MOVE.fullmatch(value):
        return False
    return chess.Move.from_uci(value) in chess.Board(room["board"]["fen"]).legal_moves


async def reveal(code: str, user_id: int) -> JsonObject:
    """The host reveals the correct answer to the question."""
    def change(room: JsonObject) -> None:
        _host(room, user_id)
        if not room.get("question"):
            raise DomainError("study_question_closed")
        room["question"]["revealed"] = True
    return await _changed(code, user_id, change)
