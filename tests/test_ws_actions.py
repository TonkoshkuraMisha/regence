# --- FILE: tests/test_ws_actions.py ---
"""
WebSocket actions (src/api/websockets.py): refusals and rare handler branches - chat, spectators, cancel, berserk,
resign, draw, rematch, invitations, a move with the game result, snapshot on reconnect. Messages go through
the real matchmaking_endpoint (as in test_ws_rate_limit.py), DB sessions are test ones.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import WebSocketDisconnect
from sqlalchemy import select

from src.api import websockets as ws_module
from src.api.websockets import matchmaking_endpoint
from src.core.errors import DomainError
from src.db.session import get_session_factory
from src.main import app
from src.models.user import User
from src.services import arena as arena_service
from src.services.game_state import state_manager
from tests.state_setup import set_state_fields

_CLOSE = object()


class QueueSocket:
    """WebSocket-WebSocket stub: incoming messages are a queue, outgoing ones are recorded."""

    def __init__(self):
        self.incoming: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []
        self.closed_with: int | None = None

    async def accept(self):
        pass

    async def send_text(self, text: str):
        self.sent.append(json.loads(text))

    async def receive_text(self):
        item = await self.incoming.get()
        if item is _CLOSE:
            raise WebSocketDisconnect(code=1001)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, str) else json.dumps(item)

    async def close(self, code: int = 1000):
        self.closed_with = code

    def events(self, event: str) -> list[dict]:
        return [m for m in self.sent if m.get("event") == event]

    def codes(self) -> list[str]:
        return [m["code"] for m in self.events("error") if "code" in m]


async def _run(user: User, messages: list, *, close: bool = True) -> QueueSocket:
    socket = QueueSocket()
    for message in messages:
        socket.incoming.put_nowait(message)
    if close:
        socket.incoming.put_nowait(_CLOSE)
    await asyncio.wait_for(matchmaking_endpoint(socket, user, app.dependency_overrides[get_session_factory]()), timeout=10)
    return socket


@pytest.fixture
async def duo(db_session):
    """Two players in the DB and a running game in Redis (id 7001), plus an outside spectator."""
    users = [User(
        username=f"wa_{i}", hashed_password="pw", bullet_rating=1500, blitz_rating=1500, rapid_rating=1500,
        classical_rating=1500,
    ) for i in range(3)]
    db_session.add_all(users)
    await db_session.commit()
    white, black, watcher = users
    await state_manager.initialize_game(7001, white.id, black.id, 180000, 0)
    return white, black, watcher


GID = 7001


async def test_reconnect_sends_snapshot_with_arena_and_draw_offer(duo):
    white, black, _ = duo
    await set_state_fields(GID, {"draw_offer": str(black.id), "arena_id": 5})
    socket = await _run(white, [])
    snap = socket.events("match_found")[0]
    assert snap["game_id"] == GID and snap["color"] == "white" and snap["arena_id"] == 5
    assert snap["draw_offer_from"] == black.id
    assert snap["black_username"] == black.username


async def test_no_snapshot_for_finished_game(duo):
    white, _, _ = duo
    await set_state_fields(GID, {"status": "completed"})
    socket = await _run(white, [])
    assert not socket.events("match_found")


async def test_connection_survives_unexpected_error_in_receive(duo):
    white, _, _ = duo
    socket = QueueSocket()
    socket.incoming.put_nowait(RuntimeError("boom"))
    await asyncio.wait_for(matchmaking_endpoint(socket, white, app.dependency_overrides[get_session_factory]()), timeout=5)
    assert socket.events("connected")


async def test_a_socket_the_server_closed_ends_quietly_not_as_an_error(duo, caplog):
    """
    Load test of 01.01.2027: when the server closes a socket itself (a slow peer, a revoked session), starlette refuses
    the pending receive_text with a RuntimeError. That was logged as an unexpected error - 22 Sentry events per run.
    """
    from starlette.websockets import WebSocketState

    white, _, _ = duo
    socket = QueueSocket()
    socket.application_state = WebSocketState.DISCONNECTED
    socket.incoming.put_nowait(RuntimeError('WebSocket is not connected. Need to call "accept" first.'))
    with caplog.at_level("INFO", logger="src.api.websockets"):
        await asyncio.wait_for(
            matchmaking_endpoint(socket, white, app.dependency_overrides[get_session_factory]()), timeout=5,
        )
    records = [r for r in caplog.records if r.name == "src.api.websockets"]
    assert not [r for r in records if r.levelname == "ERROR"]
    assert any(r.getMessage() == "ws_disconnected" and getattr(r, "closed_by", None) == "server" for r in records)


async def test_a_runtime_error_on_an_open_socket_is_still_an_error(duo, caplog):
    white, _, _ = duo
    socket = QueueSocket()
    socket.incoming.put_nowait(RuntimeError("boom"))
    with caplog.at_level("INFO", logger="src.api.websockets"):
        await asyncio.wait_for(
            matchmaking_endpoint(socket, white, app.dependency_overrides[get_session_factory]()), timeout=5,
        )
    assert any(r.levelname == "ERROR" and "unexpected error" in r.getMessage() for r in caplog.records)


async def test_unknown_action_gets_a_code_not_an_internal_error(duo):
    """Protocol v2 (35.9): an unknown action is answered with unknown_action instead of silence."""
    white, _, _ = duo
    socket = await _run(white, [{"action": "from_the_future"}])
    assert socket.codes() == ["unknown_action"]


async def test_handler_crash_becomes_internal_error(duo, monkeypatch):
    white, _, _ = duo

    async def boom(ctx, data):
        raise RuntimeError("bug")

    monkeypatch.setitem(ws_module.ACTION_HANDLERS, "leave_queue", boom)
    socket = await _run(white, [{"action": "leave_queue"}])
    assert socket.codes() == ["internal_error"]


async def test_rate_limited_non_move_gets_plain_error(duo, monkeypatch):
    white, _, _ = duo
    monkeypatch.setitem(ws_module.WS_RATE_LIMITS, "lobby", (1, 60))
    socket = await _run(white, [{"action": "leave_queue"}] * 2)
    assert socket.codes() == ["rate_limited"]
    assert socket.events("error")[0].get("pgn") is None


async def test_refused_move_with_bad_game_id_has_no_position(duo):
    """A malformed game id is refused by the schema; with no valid game there is no position to send back."""
    white, _, _ = duo
    socket = await _run(white, [{"action": "make_move", "game_id": "abc", "move": "e2e4"}])
    assert socket.codes() == ["invalid_message"]
    assert "fen" not in socket.events("error")[0]


# --- Lobby and invitations -----------------------------------------------------------------

async def test_accept_challenge_requires_target_and_reports_matchmaker_error(duo):
    white, black, _ = duo
    socket = await _run(white, [
        {"action": "accept_challenge"},  # without target_user_id - refused by the schema
        {"action": "accept_challenge", "target_user_id": "x"},  # garbage - refused by the schema
        {"action": "accept_challenge", "target_user_id": white.id},  # oneself
    ])
    assert socket.codes() == ["invalid_message", "invalid_message", "own_challenge"]


async def test_accept_challenge_by_ticket_is_one_handle_and_bounded(duo):
    """Task 39.214a: the lobby accepts by ticket; exactly one of ticket and target_user_id, a bounded ticket, and an
    unknown ticket is challenge_gone like a challenge taken meanwhile."""
    white, black, _ = duo
    socket = await _run(white, [
        {"action": "accept_challenge", "ticket": "0" * 24, "target_user_id": black.id},   # two handles
        {"action": "accept_challenge", "ticket": "0" * 65},                               # past TICKET_MAX_CHARS
        {"action": "accept_challenge", "ticket": "\u0436" * 24},                         # not hex (compare_digest)
        {"action": "accept_challenge", "ticket": "0" * 24},                               # no such challenge
    ])
    assert socket.codes() == ["invalid_message", "invalid_message", "invalid_message", "challenge_gone"]


async def test_invite_creation_and_acceptance_errors(duo):
    watcher = duo[2]
    socket = await _run(watcher, [
        {"action": "create_invite", "color_pref": "white", "rated": False, "variant": "standard"},
        {"action": "accept_invite", "code": "   "},  # empty code - ignored
        {"action": "accept_invite", "code": "NOSUCH"},
    ])
    created = socket.events("invite_created")[0]
    assert created["color_pref"] == "white" and created["rated"] is False
    assert socket.codes() == ["invite_invalid"]


# --- Spectators ------------------------------------------------------------------------------

async def test_spectate_lifecycle(duo):
    _, _, watcher = duo
    socket = await _run(watcher, [
        {"action": "spectate_game", "game_id": GID},
        {"action": "leave_spectate", "game_id": GID},
        {"action": "spectate_game", "game_id": GID},
        {"action": "leave_spectate"},  # no id - all games
        {"action": "spectate_game", "game_id": 999999},  # unknown - ignored
    ])
    assert len(socket.events("spectate_started")) == 2
    assert len(socket.events("spectate_left")) == 2

    await set_state_fields(GID, {"status": "completed"})
    socket = await _run(watcher, [{"action": "spectate_game", "game_id": GID}])
    assert socket.codes() == ["spectate_unavailable"]


# --- Chat ----------------------------------------------------------------------------------

async def test_the_chat_of_a_game_closes_some_time_after_its_end(duo):
    """Redis key audit 27.12 (39.216): a player wrote into any of their old games, each bringing back a chat copy for
    two days. The chat stays open for game_chat_log.POST_GAME_CHAT_MS after the end, then refuses."""
    from src.services import game_chat_log

    white, _, _ = duo
    now = state_manager.clock.now_ms()
    await set_state_fields(GID, {"status": "completed", "ended_at": str(now - 60_000)})
    socket = await _run(white, [{"action": "chat_message", "game_id": GID, "text": "gg"}])
    assert len(socket.events("chat_message")) == 1 and socket.codes() == []

    await set_state_fields(GID, {"ended_at": str(now - game_chat_log.POST_GAME_CHAT_MS - 1)})
    socket = await _run(white, [{"action": "chat_message", "game_id": GID, "text": "hello again"},
                                {"action": "chat_message", "game_id": GID,
                                 "preset": next(iter(ws_module.CHAT_PRESETS))}])
    assert socket.codes() == ["chat_game_over", "chat_game_over"] and not socket.events("chat_message")
    assert [r["text"] for r in await game_chat_log._records(GID)] == ["gg"]


async def test_the_post_game_chat_stays_open_after_a_real_finish(duo, db_session):
    """Review of 39.216 (P1): the regular finish clears the game's hash at once, and the state restored from the
    database for the next chat line had no end time - "gg" two seconds after a resignation was refused. The restored
    state takes it from the game's finished_at."""
    from src.models.game import Game, GameStatus

    white, black, _ = duo
    game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=False)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(game.id, white.id, black.id, 180000, 0)
    assert (await _run(white, [{"action": "resign", "game_id": game.id}])).events("game_over")
    assert not await state_manager.redis.exists(state_manager._get_key(game.id))     # the finish cleared the hash

    socket = await _run(black, [{"action": "chat_message", "game_id": game.id, "text": "gg"}])
    assert socket.codes() == [] and len(socket.events("chat_message")) == 1

    await db_session.refresh(game)
    game.finished_at = datetime.now(UTC) - timedelta(hours=1)        # long over now
    await db_session.commit()
    await state_manager.clear_game_state(game.id)
    socket = await _run(black, [{"action": "chat_message", "game_id": game.id, "text": "hello again"}])
    assert socket.codes() == ["chat_game_over"]


def test_a_finished_game_without_its_end_time_takes_no_chat():
    from src.services.game_chat_log import POST_GAME_CHAT_MS, chat_open

    assert chat_open({"status": "in_progress"}, 10**13)
    assert chat_open({"status": "completed", "ended_at": "1000"}, 1000 + POST_GAME_CHAT_MS)
    assert not chat_open({"status": "completed", "ended_at": "1000"}, 1001 + POST_GAME_CHAT_MS)
    assert not chat_open({"status": "completed"}, 1000)          # no end time known (a game without finished_at)


async def test_chat_rules(duo, db_session):
    white, _, watcher = duo
    preset = next(iter(ws_module.CHAT_PRESETS))
    socket = await _run(white, [
        {"action": "chat_message", "game_id": GID, "preset": "no-such-preset"},  # ignored
        {"action": "chat_message", "game_id": GID, "text": "   "},  # empty - ignored
        {"action": "chat_message", "game_id": GID, "preset": preset},
    ])
    sent = socket.events("chat_message")
    assert len(sent) == 1 and sent[0]["preset"] == preset and sent[0]["text"] == ""

    outsider = await _run(watcher, [{"action": "chat_message", "game_id": GID, "text": "hi"}])
    assert outsider.codes() == ["chat_forbidden"]

    db_user = await db_session.get(User, white.id)
    db_user.chat_banned_until = datetime.now(UTC) + timedelta(days=1)
    await db_session.commit()
    banned = await _run(white, [{"action": "chat_message", "game_id": GID, "text": "hi"}])
    assert banned.codes() == ["writing_banned"]


async def test_free_chat_text_is_kept_for_checking_reports(duo):
    """Task 39.14: the relayed text (as sent, cut to 140) is kept for the report check; a quick phrase is not text."""
    from src.services import game_chat_log

    white, _, _ = duo
    await _run(white, [{"action": "chat_message", "game_id": GID, "text": "  well played  "},
                       {"action": "chat_message", "game_id": GID, "preset": next(iter(ws_module.CHAT_PRESETS))}])
    assert await game_chat_log.said(GID, white.id, "well played")
    assert not await game_chat_log.said(GID, white.id, "")


async def test_chat_with_a_kid_takes_only_quick_phrases(duo, db_session):
    """Kid mode (task 23.1): in a game with a kid neither side sends free text; quick phrases still go through."""
    white, black, _ = duo
    kid = await db_session.get(User, black.id)
    kid.kid_mode = True
    await db_session.commit()
    preset = next(iter(ws_module.CHAT_PRESETS))
    socket = await _run(white, [
        {"action": "chat_message", "game_id": GID, "text": "hello"},
        {"action": "chat_message", "game_id": GID, "preset": preset},
    ])
    assert socket.codes() == ["chat_kid_mode"]
    sent = socket.events("chat_message")
    assert len(sent) == 1 and sent[0]["preset"] == preset


# --- Cancel, berserk ----------------------------------------------------------------------

async def test_abort_branches(duo, monkeypatch):
    white, _, _ = duo

    async def arena_game(db, gid):
        return True

    monkeypatch.setattr(arena_service, "is_arena_game", arena_game)
    socket = await _run(white, [{"action": "abort_game", "game_id": GID}])
    assert socket.codes() == ["arena_no_abort"]

    async def regular(db, gid):
        return False

    monkeypatch.setattr(arena_service, "is_arena_game", regular)
    await set_state_fields(GID, {"state_version": 3})
    socket = await _run(white, [{"action": "abort_game", "game_id": GID}])
    assert socket.codes() == ["abort_too_late"]


async def test_berserk_branches(duo, monkeypatch):
    white, _, _ = duo
    outcomes = iter([DomainError("berserk_unavailable"), None])

    async def fake_berserk(db, gid, uid):
        out = next(outcomes)
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr(arena_service, "berserk", fake_berserk)
    socket = await _run(white, [{"action": "berserk", "game_id": GID}] * 2)
    assert socket.codes() == ["berserk_unavailable"]
    assert not socket.events("berserk")  # repeated berserk - silence

    async def ok(db, gid, uid):
        return {"color": "white", "state": await state_manager.get_game_state(gid)}

    monkeypatch.setattr(arena_service, "berserk", ok)
    socket = await _run(white, [{"action": "berserk", "game_id": GID}])
    assert socket.events("berserk")[0]["color"] == "white"


# --- Resign and draw ------------------------------------------------------------------------

async def test_resign_loses_race_to_other_ending(duo, monkeypatch):
    white, _, _ = duo

    async def lost(*args, **kwargs):
        return False

    monkeypatch.setattr(state_manager, "claim_game_end", lost)
    socket = await _run(white, [{"action": "resign", "game_id": GID}])
    assert not socket.events("game_over") and not socket.codes()


async def test_draw_offer_flow_and_refusals(duo, monkeypatch):
    white, black, _ = duo
    # nothing to accept
    socket = await _run(white, [{"action": "accept_draw", "game_id": GID}])
    assert socket.codes() == ["no_draw_offer"]
    # nothing to decline - ignored
    socket = await _run(white, [{"action": "decline_draw", "game_id": GID}])
    assert not socket.events("error")

    # Before both players have moved no offer is taken (task 46.6, K-5: the board's button is disabled there too).
    socket = await _run(white, [{"action": "offer_draw", "game_id": GID}])
    assert socket.codes() == ["draw_offer_before_moves"]
    await set_state_fields(GID, {"state_version": "2"})

    # one's own offer cannot be accepted; the opponent declines it
    await _run(white, [{"action": "offer_draw", "game_id": GID}])
    socket = await _run(white, [{"action": "accept_draw", "game_id": GID}])
    assert socket.codes() == ["no_draw_offer"]
    assert not (await _run(white, [{"action": "decline_draw", "game_id": GID}])).events("error")
    await _run(black, [{"action": "decline_draw", "game_id": GID}])
    assert not (await state_manager.get_game_state(GID)).get("draw_offer")

    # draw accepted, but the offer vanished before the claim - the game continues
    await set_state_fields(GID, {"draw_offer": str(black.id)})

    async def lost(*args, **kwargs):
        return False

    monkeypatch.setattr(state_manager, "claim_game_end", lost)
    socket = await _run(white, [{"action": "accept_draw", "game_id": GID}])
    assert not socket.events("game_over")


async def _flag_white(state_version: int = 2) -> None:
    """White to move with their flag down well past any lag allowance (the timeout loop has not ticked yet)."""
    long_ago = state_manager.clock.now_ms() - 600_000
    await set_state_fields(GID, {"state_version": str(state_version), "turn": "white",
                                                "white_time_ms": "1000", "last_move_at": str(long_ago)})


async def test_a_fallen_flag_is_not_turned_into_a_draw_by_accepting_an_offer(duo):
    """
    Audit 39.84: accept_draw did not look at the clock. White's flag is down (the timeout loop has not ticked yet) and
    black's old offer stands: white's accept must not save a lost game. The game is left to the flag.
    """
    white, black, _ = duo
    await _flag_white()
    await set_state_fields(GID, {"draw_offer": str(black.id)})

    socket = await _run(white, [{"action": "accept_draw", "game_id": GID}])

    assert not socket.events("game_over")
    assert (await state_manager.get_game_state(GID))["status"] == "in_progress"
    await _loop_tick()                                  # the timeout loop takes over: the game ends on time
    assert (await state_manager.get_game_state(GID))["termination"] == "timeout"


async def _loop_tick() -> None:
    """One pass of the timeout loop at the injected clock's now, with the database write stubbed (the loop is tested)."""
    from src.services import game_state as game_state_module

    class _Sent:
        async def send_personal_message(self, message, user_id):
            return None

    async def no_followup() -> None:
        return None

    async def finish(db, game_id, result, termination="unknown", final_pgn=None):
        return {}, no_followup

    class _NoDb:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    real_finish, real_session = state_manager.finish_game_deferred, game_state_module.AsyncSessionLocal
    state_manager.finish_game_deferred, game_state_module.AsyncSessionLocal = finish, _NoDb
    try:
        await state_manager.redis.zadd("game_deadlines", {str(GID): 0})
        await state_manager.check_timeouts_once(_Sent())
    finally:
        state_manager.finish_game_deferred, game_state_module.AsyncSessionLocal = real_finish, real_session


async def test_a_flag_still_up_inside_the_lag_allowance_lets_a_draw_through(duo):
    """The review of #1004: the guard is the flag rule itself - with time left (lag quota included) the agreement ends
    the game as before."""
    white, black, _ = duo
    await set_state_fields(GID, {"state_version": "2", "turn": "white", "white_time_ms": "1000",
                                                "last_move_at": str(state_manager.clock.now_ms() - 900),
                                                "draw_offer": str(black.id)})

    socket = await _run(white, [{"action": "accept_draw", "game_id": GID}])

    assert socket.events("game_over")[0]["reason"] == "draw_agreement"


async def test_a_resignation_does_not_overtake_the_opponents_fallen_flag(duo):
    """Audit 39.84: black resigning while white's flag is already down would hand white a game white lost on time."""
    _, black, _ = duo
    await _flag_white()

    socket = await _run(black, [{"action": "resign", "game_id": GID}])

    assert not socket.events("game_over")
    assert (await state_manager.get_game_state(GID))["status"] == "in_progress"


async def test_draw_offer_after_game_ended_is_ignored(duo, monkeypatch):
    white, _, _ = duo

    async def ended(*args, **kwargs):
        return None

    monkeypatch.setattr(state_manager, "update_if_in_progress", ended)
    await set_state_fields(GID, {"state_version": "2"})   # both have moved: the offer gets that far
    socket = await _run(white, [{"action": "offer_draw", "game_id": GID}, {"action": "decline_draw", "game_id": GID}])
    assert not socket.events("draw_offered") and not socket.codes()


async def test_a_resent_game_action_after_the_end_gets_no_answer_and_changes_nothing(duo):
    """
    Task 39.188 (I2): the client sends a kept game action again on its next socket. If the first copy already ended the
    game, every copy is ignored without an answer - no second game_over, no refusal shown, the result stays.
    """
    white, black, _ = duo
    first = await _run(white, [{"action": "resign", "game_id": GID}])
    assert len(first.events("game_over")) == 1
    ended = await state_manager.get_game_state(GID)
    assert ended["status"] != "in_progress"

    resent = await _run(white, [
        {"action": "resign", "game_id": GID}, {"action": "abort_game", "game_id": GID},
        {"action": "claim_abandoned", "game_id": GID, "claim": "win"}, {"action": "offer_draw", "game_id": GID},
        {"action": "decline_draw", "game_id": GID},
    ])
    answered = await _run(black, [{"action": "accept_draw", "game_id": GID}])
    for socket in (resent, answered):
        assert not socket.events("game_over") and not socket.events("match_found") and not socket.codes()
    after = await state_manager.get_game_state(GID)
    assert (after.get("result"), after.get("termination")) == (ended.get("result"), ended.get("termination"))


# --- Rematch -------------------------------------------------------------------------------

async def test_rematch_flow(duo):
    white, black, _ = duo
    await set_state_fields(GID, {"status": "completed"})
    socket = await _run(black, [{"action": "accept_rematch", "game_id": GID}])
    assert socket.codes() == ["no_rematch_offer"]

    await _run(white, [{"action": "offer_rematch", "game_id": GID}])
    assert (await state_manager.get_game_state(GID))["rematch_offer"] == str(white.id)
    # one's own offer cannot be accepted
    assert (await _run(white, [{"action": "accept_rematch", "game_id": GID}])).codes() == ["no_rematch_offer"]

    declined = await _run(black, [{"action": "decline_rematch", "game_id": GID}])
    assert not declined.codes()
    assert not (await state_manager.get_game_state(GID)).get("rematch_offer")

    # an accepted offer creates a game with swapped colors
    await _run(white, [{"action": "offer_rematch", "game_id": GID}])
    accepted = await _run(black, [{"action": "accept_rematch", "game_id": GID}])
    started = accepted.events("match_found")
    assert started and started[-1]["color"] == "white"  # Black from the previous game is now White


async def test_an_arena_game_has_no_rematch(duo, monkeypatch):
    """Task 48.23: a rematch of an arena game would be a game outside the tournament - the player goes back to it."""
    white, black, _ = duo
    await set_state_fields(GID, {"status": "completed"})

    async def arena_game(db, gid):
        return True

    monkeypatch.setattr(arena_service, "is_arena_game", arena_game)
    offered = await _run(white, [{"action": "offer_rematch", "game_id": GID}])
    assert offered.codes() == ["arena_no_rematch"]
    assert not (await state_manager.get_game_state(GID)).get("rematch_offer")
    # An offer left from before (another client, an old tab) is not taken either: no game starts.
    await state_manager.set_rematch_offer(GID, str(white.id))
    accepted = await _run(black, [{"action": "accept_rematch", "game_id": GID}])
    assert accepted.codes() == ["arena_no_rematch"] and not accepted.events("match_found")


def _record_rematch_declined(monkeypatch) -> list[tuple[int, dict]]:
    """Every rematch_declined the server sends, with its receiver (the receiver need not be connected)."""
    sent: list[tuple[int, dict]] = []
    real_send = ws_module.manager.send_personal_message

    async def record_send(message, user_id):
        if message.get("event") == "rematch_declined":
            sent.append((user_id, message))
        await real_send(message, user_id)

    monkeypatch.setattr(ws_module.manager, "send_personal_message", record_send)
    return sent


async def test_a_decline_needs_a_rematch_offer_and_is_taken_once(duo, monkeypatch):
    """
    Task 51.3: decline_rematch used to clear the mark and tell the opponent "declined" (with a sound) on any game, any
    status, with no offer at all - so it could be repeated at will. Now it takes an existing offer of a finished game
    atomically: a decline, a withdrawal of one's own offer, never a second one for the same offer.
    """
    white, black, _ = duo
    sent = _record_rematch_declined(monkeypatch)
    decline = {"action": "decline_rematch", "game_id": GID}

    await _run(black, [decline])                       # a game in progress: no rematch to decline
    await set_state_fields(GID, {"status": "completed"})
    await _run(black, [decline])                       # finished, but nothing was offered
    assert sent == []

    await _run(white, [{"action": "offer_rematch", "game_id": GID}])
    await _run(black, [decline, decline])              # a double click, two tabs: the opponent hears it once
    assert sent == [(white.id, {"event": "rematch_declined", "game_id": GID, "player_id": black.id})]
    assert not (await state_manager.get_game_state(GID)).get("rematch_offer")

    sent.clear()
    await _run(white, [{"action": "offer_rematch", "game_id": GID}])
    await _run(white, [decline])                       # one's own offer withdrawn
    assert sent == [(black.id, {"event": "rematch_declined", "game_id": GID, "player_id": white.id})]
    assert not (await state_manager.get_game_state(GID)).get("rematch_offer")


async def test_a_decline_never_crosses_a_block(duo, db_session, monkeypatch):
    """Task 51.3: a blocked ex-opponent cannot make the other side's board sound with declines."""
    from src.models.social import Block

    white, black, _ = duo
    sent = _record_rematch_declined(monkeypatch)
    await set_state_fields(GID, {"status": "completed"})
    await _run(white, [{"action": "offer_rematch", "game_id": GID}])
    db_session.add(Block(blocker_id=white.id, blocked_id=black.id))
    await db_session.commit()
    declined = await _run(black, [{"action": "decline_rematch", "game_id": GID}])
    assert sent == [] and not declined.codes()          # silent: the block is not told
    assert (await state_manager.get_game_state(GID))["rematch_offer"] == str(white.id)
    # The one who offered and then blocked still takes the stale offer back - silently too (review of #863).
    withdrawn = await _run(white, [{"action": "decline_rematch", "game_id": GID}])
    assert sent == [] and not withdrawn.codes()
    assert not (await state_manager.get_game_state(GID)).get("rematch_offer")


async def test_a_block_closes_rematch_and_chat_between_the_players(duo, db_session):
    """
    Task 39.9: a block between the players of a finished game refuses the rematch offer (no event, no bell) and the
    chat; an offer made before the block cannot be accepted after it.
    """
    from src.models.social import Block, Notification

    white, black, _ = duo
    # A just finished game, as claim_game_end leaves it (its end time keeps the chat open, task 39.216).
    await set_state_fields(GID, {"status": "completed", "ended_at": str(state_manager.clock.now_ms())})
    await _run(white, [{"action": "offer_rematch", "game_id": GID}])  # offered while they still get on
    db_session.add(Block(blocker_id=black.id, blocked_id=white.id))
    await db_session.commit()

    # black blocked white: black is told it was their own block, white is not told why (task 46.8).
    assert (await _run(black, [{"action": "accept_rematch", "game_id": GID}])).codes() == ["contact_you_blocked"]
    await db_session.execute(Notification.__table__.delete())
    await db_session.commit()
    offered = await _run(white, [{"action": "offer_rematch", "game_id": GID}])
    assert offered.codes() == ["challenge_closed"] and not offered.events("rematch_offered")
    bell = (await db_session.execute(select(Notification).where(Notification.user_id == black.id))).scalars().all()
    assert bell == []
    chat = await _run(white, [{"action": "chat_message", "game_id": GID, "text": "hi"},
                              {"action": "chat_message", "game_id": GID, "preset": next(iter(ws_module.CHAT_PRESETS))}])
    assert chat.codes() == ["chat_closed", "chat_closed"] and not chat.events("chat_message")


async def test_a_child_gets_a_rematch_offer_only_from_a_followed_player(duo, db_session):
    """Kid mode (owner decision 9.1): a rematch is a personal invitation, so a child only from players it follows."""
    from src.models.social import Follow

    white, black, _ = duo
    kid = await db_session.get(User, black.id)
    kid.kid_mode = True
    await db_session.commit()
    await set_state_fields(GID, {"status": "completed"})
    assert (await _run(white, [{"action": "offer_rematch", "game_id": GID}])).codes() == ["challenge_closed"]
    db_session.add(Follow(follower_id=black.id, followee_id=white.id))
    await db_session.commit()
    await _run(white, [{"action": "offer_rematch", "game_id": GID}])
    assert (await state_manager.get_game_state(GID))["rematch_offer"] == str(white.id)


async def test_create_rematch_for_chess960_and_hourglass(duo, monkeypatch):
    white, black, db = duo[0], duo[1], None
    from src.services import matchmaker as mm_module

    captured: list[dict] = []

    async def fake_start(**kwargs):
        captured.append(kwargs)
        return {"game_id": 1}

    monkeypatch.setattr(mm_module.matchmaker, "start_pvp_game", fake_start)
    monkeypatch.setattr(ws_module, "game_variant", lambda fen, pgn: "chess960")
    monkeypatch.setattr(ws_module, "start_fen_of", lambda pgn: None)
    prev = {"white_id": str(white.id), "black_id": str(black.id), "base_time_ms": "60000", "increment_ms": "0"}
    await ws_module.create_rematch_game(db, prev)
    assert captured[0]["odds"]["kind"] == "chess960" and captured[0]["white_id"] == black.id

    monkeypatch.setattr(ws_module, "game_variant", lambda fen, pgn: "standard")
    monkeypatch.setattr(ws_module, "is_hourglass", lambda state: True)
    await ws_module.create_rematch_game(db, prev)
    assert captured[1]["odds"]["hourglass"] is True


# --- Moves ---------------------------------------------------------------------------------

async def test_move_input_validation_and_error_replies(duo):
    white, black, _ = duo
    socket = await _run(white, [
        {"action": "make_move", "game_id": GID},  # no move
        {"action": "make_move", "game_id": GID, "move": "e2e4e4e4e4e4"},  # too long
        {"action": "make_move", "game_id": GID, "move": 5},  # not a string
        {"action": "make_move", "game_id": True, "move": "e2e4"},  # a bool instead of an id
        {"action": "make_move", "game_id": GID, "move": "e2e5", "state_version": True, "time_taken_ms": -5},
        {"action": "make_move", "game_id": GID, "move": "e2e5"},  # well-formed but illegal
    ])
    # Protocol v2 (35.9): every malformed move is refused by the schema with the field; an illegal one by the rules.
    assert [e.get("code") or e.get("reason") for e in socket.events("error")] == ["invalid_message"] * 5 + [
        "illegal_move"]
    assert [e["params"]["field"] for e in socket.events("error")[:5]] == [
        "move", "move", "move", "game_id", "state_version"]
    assert all("fen" in e for e in socket.events("error")[:3])  # a refused move gets the position back

    # repeating a command with the same command_id - applied once, acknowledged
    move = {"action": "make_move", "game_id": GID, "move": "e2e4", "command_id": "c1", "time_taken_ms": 12.5}
    socket = await _run(white, [move, move])
    assert len(socket.events("move_made")) == 1 and len(socket.events("move_ack")) == 1


async def test_an_outsider_repeating_a_known_command_gets_no_position(duo):
    """
    Audit 39.82 (kids): a command id reaches spectators in move_made, and a repeat used to be acknowledged before the
    participant check - so a watcher swept away from a child's game by kid mode could keep reading its FEN and PGN from
    move_ack. An outsider's repeat is refused like any outsider's move (not_your_turn, no position); the player's own
    repeat is still acknowledged.
    """
    white, _, watcher = duo
    move = {"action": "make_move", "game_id": GID, "move": "e2e4", "command_id": "known-1"}
    await _run(white, [move])

    socket = await _run(watcher, [move])

    assert not socket.events("move_ack") and not socket.events("move_made")
    refusal = socket.events("error")[-1]
    assert refusal.get("reason") == "not_your_turn"
    assert "fen" not in refusal and "pgn" not in refusal
    assert len((await _run(white, [move])).events("move_ack")) == 1


async def test_an_outsider_gets_no_ack_when_only_the_command_set_outlived_the_game_hash(duo):
    """
    Audit 39.82, the review of #999: with the game hash gone and the command set kept, the repeat check cannot see the
    players; the acknowledgement is built only for a player of the game the state is restored for.
    """
    white, _, watcher = duo
    move = {"action": "make_move", "game_id": GID, "move": "e2e4", "command_id": "known-2"}
    await _run(white, [move])
    await state_manager.redis.delete(state_manager._get_key(GID))

    socket = await _run(watcher, [move])

    assert not socket.events("move_ack")
    assert socket.events("error")[-1].get("reason") == "not_your_turn"


async def test_move_survives_a_database_sync_failure(duo, monkeypatch):
    white, _, _ = duo

    async def boom(*args, **kwargs):
        raise RuntimeError("db hiccup")

    monkeypatch.setattr(state_manager, "write_db_copies", boom)
    socket = await _run(white, [{"action": "make_move", "game_id": GID, "move": "e2e4"}])
    assert len(socket.events("move_made")) == 1


async def test_a_move_writes_its_telemetry_row_in_its_own_transaction(duo):
    """
    Task 39.19: the telemetry row was a separate RPUSH after the move, so a failure lost it - the Moves record and the
    [%clk] of the PGN. It is now written with the move; the client's facts give the lag estimate and the blur flag, the
    time per move is the server's, and a premove claim counts only for an instant move.
    """
    white, _, _ = duo
    await _run(white, [{"action": "make_move", "game_id": GID, "move": "e2e4", "command_id": "t1",
                        "time_taken_ms": 0, "window_blurred": True, "is_premove": True}])
    rows = (await state_manager.read_finished_game(GID))[1]
    assert len(rows) == 1
    row = rows[0]
    assert (row["player_id"], row["notation"], row["window_blurred_before_move"]) == (white.id, "e2e4", True)
    assert row["network_lag_ms"] == row["time_taken_ms"] >= 0 and row["clock_after_ms"] > 0
    # A repeat of the same command is applied once - and gets no second row.
    await _run(white, [{"action": "make_move", "game_id": GID, "move": "e2e4", "command_id": "t1"}])
    assert len((await state_manager.read_finished_game(GID))[1]) == 1


async def test_the_game_ending_move_queues_no_copy_and_the_finish_writes_the_final_state(duo, monkeypatch, db_session):
    """
    Review of #1910: a copy of the mating move would hold a second pool connection while the finish held the row. The
    finish writes the whole final state from Redis instead - the side to move and the last move's time included.
    """
    from src.models.game import Game, GameStatus

    white, black, _ = duo
    fen = "6k1/5ppp/8/8/8/8/8/R6K w - - 0 1"
    db_session.add(Game(id=7005, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                        base_time_ms=180000, increment_ms=0, board_fen=fen, initial_fen=fen, turn="w"))
    await db_session.commit()
    await state_manager.initialize_game(7005, white.id, black.id, 180000, 0, start_fen=fen)
    copies: list[int] = []

    async def record_copy(db, batch):
        copies.extend(batch)

    monkeypatch.setattr(state_manager, "write_db_copies", record_copy)
    await _run(white, [{"action": "make_move", "game_id": 7005, "move": "a1a8"}])
    assert copies == []
    db_session.expire_all()
    row = await db_session.get(Game, 7005)
    assert row.status == GameStatus.COMPLETED and row.turn == "b" and row.last_move_at and row.state_version == 1


async def test_the_mate_and_game_over_go_out_before_the_follow_up_work(duo, monkeypatch, db_session):
    """
    Task 39.11: the anti-cheat, the next Swiss round and the analysis wait until the players got the last move and
    game_over - before, the opponent waited for them with the clock running, and the next match_found could come first.
    """
    from src.models.game import Game, GameStatus
    from src.services.connection_manager import manager

    white, black, _ = duo
    fen = "6k1/5ppp/8/8/8/8/8/R6K w - - 0 1"
    db_session.add(Game(id=7004, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                        base_time_ms=180000, increment_ms=0, board_fen=fen, initial_fen=fen))
    await db_session.commit()
    await state_manager.initialize_game(7004, white.id, black.id, 180000, 0, start_fen=fen)
    order: list[str] = []
    send = manager.send_personal_message

    async def recording_send(message, user_id):
        if message.get("event") in ("move_made", "game_over"):
            order.append(f"{message['event']}:{user_id}")
        return await send(message, user_id)

    async def follow_up(game_id, rated):
        order.append("follow-up")

    monkeypatch.setattr(manager, "send_personal_message", recording_send)
    monkeypatch.setattr(state_manager, "_after_finish", follow_up)
    await _run(white, [{"action": "make_move", "game_id": 7004, "move": "a1a8"}])
    assert order[-1] == "follow-up"
    assert f"game_over:{black.id}" in order and f"move_made:{black.id}" in order


async def test_checkmate_finishes_game_and_failed_finish_still_shows_last_move(duo, monkeypatch, db_session):
    white, black, _ = duo
    from src.models.game import Game, GameStatus

    # The game must be in the DB for finish_game; the position is mate in one (Ra8#).
    fen = "6k1/5ppp/8/8/8/8/8/R6K w - - 0 1"
    game = Game(id=7002, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, board_fen=fen, initial_fen=fen)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(7002, white.id, black.id, 180000, 0, start_fen=fen)

    socket = await _run(white, [{"action": "make_move", "game_id": 7002, "move": "a1a8"}])
    assert socket.events("game_over")[0]["reason"] in ("checkmate", "mate")

    # finish_game failed: the last move is still broadcast, the error goes to internal_error
    game2 = Game(id=7003, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                 base_time_ms=180000, increment_ms=0, board_fen=fen, initial_fen=fen)
    db_session.add(game2)
    await db_session.commit()
    await state_manager.initialize_game(7003, white.id, black.id, 180000, 0, start_fen=fen)

    async def boom(*args, **kwargs):
        raise RuntimeError("db down")

    monkeypatch.setattr(state_manager, "finish_game_deferred", boom)
    socket = await _run(white, [{"action": "make_move", "game_id": 7003, "move": "a1a8"}])
    assert socket.events("move_made") and socket.codes() == ["internal_error"]


async def test_a_rematch_offer_is_taken_once_and_restored_when_the_game_cannot_start(duo, monkeypatch):
    white, black, _watcher = duo
    await set_state_fields(GID, {"status": "completed", "rematch_offer": str(white.id)})
    # Two accepts: the first takes the offer, the second finds none (review 03.12.2026, F-08).
    assert await state_manager.take_rematch_offer(GID, black.id) == white.id
    assert await state_manager.take_rematch_offer(GID, black.id) is None

    async def busy(*args, **kwargs):
        raise ws_module.MatchmakingError("opponent_in_game")

    await state_manager.set_rematch_offer(GID, str(white.id))
    monkeypatch.setattr(ws_module, "create_rematch_game", busy)
    await _run(black, [{"action": "accept_rematch", "game_id": GID}])
    assert (await state_manager.get_game_state(GID))["rematch_offer"] == str(white.id)  # still valid


async def test_a_rematch_mark_never_recreates_an_expired_game_state():
    assert await state_manager.set_rematch_offer(424242, "1") is False
    assert await state_manager.get_game_state(424242) is None


# --- Review 03.12.2026: the hot path of a move, the database session, the connection cap, pings, kid spectators ----

async def test_the_opponent_gets_the_move_before_the_database_copy_is_written(duo, monkeypatch):
    white, black, _watcher = duo
    order: list[str] = []
    real_send = ws_module.manager.send_personal_message

    async def record_send(message, user_id):
        if message.get("event") == "move_made" and user_id == black.id:
            order.append("opponent_notified")
        await real_send(message, user_id)

    async def record_sync(*args, **kwargs):
        order.append("database_copy")

    monkeypatch.setattr(ws_module.manager, "send_personal_message", record_send)
    monkeypatch.setattr(state_manager, "write_db_copies", record_sync)
    await _run(white, [{"action": "make_move", "game_id": GID, "move": "e2e4", "command_id": "order-1"}])
    assert order == ["opponent_notified", "database_copy"]
    assert len((await state_manager.read_finished_game(GID))[1]) == 1  # the telemetry is still recorded


async def test_the_database_copy_runs_behind_the_move_and_the_socket_goes_on(duo, monkeypatch):
    """
    Task 40.7 (load test of 01.01.2027): the games-table copy held the player's socket loop while it waited for a
    database connection, and the pool was at its ceiling while games finished. The move action now ends once the move
    is out; the copy is written behind it and lands when its connection comes.
    """
    white, black, _watcher = duo
    monkeypatch.setattr(state_manager, "followups_inline", False)
    release = asyncio.Event()
    copied: list[int] = []

    async def slow_copy(db, batch):
        await release.wait()
        copied.extend(int(res["state_version"]) for res in batch.values())

    monkeypatch.setattr(state_manager, "write_db_copies", slow_copy)
    socket = await asyncio.wait_for(
        _run(white, [{"action": "make_move", "game_id": GID, "move": "e2e4", "command_id": "behind-1"}]), timeout=5)
    assert len(socket.events("move_made")) == 1 and copied == []   # the action ended with the copy still waiting
    assert GID in state_manager._db_copy_latest or GID in state_manager._db_copy_running
    release.set()
    await state_manager.settle_followups()
    assert copied == [1] and GID not in state_manager._db_copy_running


async def test_copies_replaced_while_they_waited_are_skipped(monkeypatch):
    """The copy task writes the newest queued state; an older version arriving late never replaces a newer one."""
    monkeypatch.setattr(state_manager, "followups_inline", False)
    first_started, release = asyncio.Event(), asyncio.Event()
    written: list[int] = []

    async def copy(db, batch):
        first_started.set()
        await release.wait()
        written.extend(int(res["state_version"]) for res in batch.values())

    monkeypatch.setattr(state_manager, "write_db_copies", copy)
    await state_manager.queue_db_copy(GID, {"state_version": 1})
    await asyncio.wait_for(first_started.wait(), timeout=5)      # version 1 is being written
    for version in (2, 4, 3):                                    # 3 arrives after 4 (two sockets)
        await state_manager.queue_db_copy(GID, {"state_version": version})
    release.set()
    await state_manager.settle_followups()
    assert written == [1, 4]
    assert GID not in state_manager._db_copy_running and GID not in state_manager._db_copy_latest


async def test_a_copy_cancelled_at_shutdown_queues_the_game_for_the_catch_up(monkeypatch):
    """
    A shutdown whose settle ran out of time cancels the copies still waiting for a connection (src/main.py): the game
    goes to the catch-up, which copies the state from Redis - the copy in flight and the one queued behind it are kept.
    """
    from src.services.game_state import DB_SYNC_PENDING_KEY
    monkeypatch.setattr(state_manager, "followups_inline", False)
    started = asyncio.Event()

    async def stuck(db, batch):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(state_manager, "write_db_copies", stuck)
    await state_manager.queue_db_copy(GID, {"state_version": 1})
    await asyncio.wait_for(started.wait(), timeout=5)
    await state_manager.queue_db_copy(GID, {"state_version": 2})
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(state_manager.settle_followups(), timeout=0.2)
    await asyncio.sleep(0)
    assert await state_manager.redis.zscore(DB_SYNC_PENDING_KEY, str(GID)) is not None
    assert GID not in state_manager._db_copy_running and GID not in state_manager._db_copy_latest


async def test_the_copies_of_a_window_go_in_one_write_newest_first_replaced(monkeypatch):
    """
    Task 40.7 (load run 10): a statement per move was the largest share of the event loop's socket writes. The copies
    queued within one DB_COPY_BATCH_WINDOW_S go to the database in one write, each game with its newest state.
    """
    monkeypatch.setattr(state_manager, "followups_inline", False)
    writes: list[dict[int, int]] = []

    async def record(db, batch):
        writes.append({game_id: int(res["state_version"]) for game_id, res in batch.items()})

    monkeypatch.setattr(state_manager, "write_db_copies", record)
    for game_id, version in ((GID, 1), (GID + 1, 1), (GID, 2), (GID + 2, 5)):
        await state_manager.queue_db_copy(game_id, {"state_version": version})
    await state_manager.settle_followups()
    assert writes == [{GID: 2, GID + 1: 1, GID + 2: 5}]


async def test_a_copy_cancelled_in_the_window_queues_the_game_for_the_catch_up(monkeypatch):
    """A shutdown that cancels the copy task while it gathers copies (the common case) sends every game to the catch-up."""
    from src.services.game_state import DB_SYNC_PENDING_KEY
    monkeypatch.setattr(state_manager, "followups_inline", False)
    written: list[int] = []

    async def record(db, batch):
        written.extend(batch)

    monkeypatch.setattr(state_manager, "write_db_copies", record)
    await state_manager.queue_db_copy(GID, {"state_version": 1})
    await state_manager.queue_db_copy(GID + 1, {"state_version": 1})
    await asyncio.sleep(0)   # the task is in its window now, as at a shutdown (settle_followups ran out of time)
    for task in list(state_manager._followups):
        task.cancel()
    await asyncio.gather(*list(state_manager._followups), return_exceptions=True)
    assert written == []
    for game_id in (GID, GID + 1):
        assert await state_manager.redis.zscore(DB_SYNC_PENDING_KEY, str(game_id)) is not None
    assert not state_manager._db_copy_latest and not state_manager._db_copy_task_on


async def test_a_held_row_is_written_again_unless_a_newer_copy_came(monkeypatch):
    """Review of #1954: a row someone held is skipped and its copy queued for the next batch - not over a newer one."""
    monkeypatch.setattr(state_manager, "followups_inline", False)
    writes: list[dict[int, int]] = []

    async def hold_first(db, batch):
        writes.append({game_id: int(res["state_version"]) for game_id, res in batch.items()})
        if len(writes) == 1:
            await state_manager.queue_db_copy(GID + 1, {"state_version": 9})   # a newer copy arrives meanwhile
            return {GID, GID + 1}
        return set()

    monkeypatch.setattr(state_manager, "write_db_copies", hold_first)
    await state_manager.queue_db_copy(GID, {"state_version": 1})
    await state_manager.queue_db_copy(GID + 1, {"state_version": 1})
    await state_manager.settle_followups()
    assert writes == [{GID: 1, GID + 1: 1}, {GID + 1: 9, GID: 1}]


async def test_a_batch_takes_at_most_its_cap_and_the_rest_follows(monkeypatch):
    from src.services import game_state
    monkeypatch.setattr(state_manager, "followups_inline", False)
    monkeypatch.setattr(game_state, "DB_COPY_BATCH_MAX", 2)
    sizes: list[int] = []

    async def record(db, batch):
        sizes.append(len(batch))

    monkeypatch.setattr(state_manager, "write_db_copies", record)
    for game_id in range(GID, GID + 5):
        await state_manager.queue_db_copy(game_id, {"state_version": 1})
    await state_manager.settle_followups()
    assert sizes == [2, 2, 1]


async def test_a_failed_copy_behind_the_move_queues_the_game_for_the_catch_up(duo, monkeypatch):
    white, _black, _watcher = duo

    async def boom(*args, **kwargs):
        raise RuntimeError("db hiccup")

    monkeypatch.setattr(state_manager, "write_db_copies", boom)
    await _run(white, [{"action": "make_move", "game_id": GID, "move": "e2e4", "command_id": "catch-up-1"}])
    from src.services.game_state import DB_SYNC_PENDING_KEY
    assert await state_manager.redis.zscore(DB_SYNC_PENDING_KEY, str(GID)) is not None
    assert GID not in state_manager._db_copy_running


async def test_a_broadcast_releases_the_database_session_first():
    calls: list[str] = []

    class Session:
        def in_transaction(self):
            return True

        async def commit(self):
            calls.append("commit")

    class Game:
        async def broadcast(self, payload):
            calls.append("broadcast")

    ctx = ws_module.ActionContext(user=None, db=Session())  # type: ignore[arg-type]
    await ctx.broadcast(Game(), {"event": "x"})  # type: ignore[arg-type]
    assert calls == ["commit", "broadcast"]


async def test_the_connection_cap_answers_try_again_later_not_a_logout(duo, monkeypatch):
    white, _black, _watcher = duo
    monkeypatch.setattr(ws_module.manager, "has_room_for", lambda user_id, ip: False)
    socket = await _run(white, [])
    assert socket.closed_with == ws_module.WS_CLOSE_FLOOD  # 1013; 1008 would log the player out


async def test_the_rtt_ping_goes_to_this_connection_only(monkeypatch):
    sent: list[str] = []

    class Socket:
        async def send_text(self, text):
            sent.append(text)
            raise asyncio.CancelledError  # one round is enough

    async def in_game(user_id):
        return GID

    monkeypatch.setattr(ws_module.lag_probe, "PING_EVERY_S", 0)
    monkeypatch.setattr(state_manager, "get_active_game_id", in_game)
    monkeypatch.setattr(ws_module.manager, "send_personal_message",
                        lambda *a, **k: pytest.fail("a ping must not go to every tab of the player"))
    with pytest.raises(asyncio.CancelledError):
        await ws_module._rtt_pinger(1, Socket())  # type: ignore[arg-type]
    assert json.loads(sent[0])["event"] == "ping"


async def test_the_first_rtt_ping_goes_out_as_the_socket_connects(monkeypatch):
    """Task 39.19: the side is measured at once - until then its lag refund is only UNMEASURED_LAG_MS."""
    sent: list[str] = []

    class Socket:
        async def send_text(self, text):
            sent.append(text)

    async def in_game(user_id):
        return GID

    async def stop(seconds):
        raise asyncio.CancelledError  # the first wait: by now the first ping must have gone

    monkeypatch.setattr(ws_module.lag_probe, "PING_EVERY_S", 3600)
    monkeypatch.setattr(state_manager, "get_active_game_id", in_game)
    monkeypatch.setattr(ws_module.asyncio, "sleep", stop)
    with pytest.raises(asyncio.CancelledError):
        await ws_module._rtt_pinger(1, Socket())  # type: ignore[arg-type]
    assert [json.loads(text)["event"] for text in sent] == ["ping"]


async def test_free_chat_text_skips_a_spectator_in_kid_mode(duo, db_session, monkeypatch):
    white, black, watcher = duo
    kid = await db_session.get(User, watcher.id)
    kid.kid_mode = True
    await db_session.commit()
    await ws_module.manager.add_spectator(GID, watcher.id)
    received: dict[int, list[dict]] = {}

    async def record_send(message, user_id):
        if message.get("event") == "chat_message":
            received.setdefault(user_id, []).append(message)

    monkeypatch.setattr(ws_module.manager, "send_personal_message", record_send)
    preset = next(iter(ws_module.CHAT_PRESETS))
    await _run(white, [
        {"action": "chat_message", "game_id": GID, "text": "good luck"},
        {"action": "chat_message", "game_id": GID, "preset": preset},
    ])
    assert [m.get("text") for m in received[black.id]] == ["good luck", ""]
    assert [m.get("preset") for m in received[watcher.id]] == [preset]  # the kid gets the quick phrase only


async def test_a_move_records_the_movers_remaining_clock_for_the_pgn(duo):
    white, _black, _watcher = duo
    await _run(white, [{"action": "make_move", "game_id": GID, "move": "e2e4", "command_id": "clk-1"}])
    (telemetry,) = (await state_manager.read_finished_game(GID))[1]
    # 3 minutes, no increment: White's clock after the move is what the server left on it (task 35.19).
    assert 170_000 < telemetry["clock_after_ms"] <= 180_000


async def test_a_second_tab_does_not_reset_the_first_one(duo):
    """Review 2, C-15: the greeting and the game snapshot go to the new connection only, not to every tab."""
    white, _black, _watcher = duo
    first_tab = QueueSocket()
    await ws_module.manager.connect(first_tab, white.id)
    second_tab = await _run(white, [])
    assert second_tab.events("connected") and second_tab.events("match_found")  # the new tab gets its game
    assert not first_tab.events("connected") and not first_tab.events("match_found")  # the playing tab is untouched
    await ws_module.manager.disconnect(white.id, first_tab)


async def test_a_player_cannot_spectate_their_own_game_and_spectators_get_the_variant(duo):
    """Review 2, N-08."""
    white, _black, watcher = duo
    own = await _run(white, [{"action": "spectate_game", "game_id": GID}])
    assert not own.events("spectate_started")
    assert white.id not in await ws_module.manager.get_spectator_ids(GID)
    seen = await _run(watcher, [{"action": "spectate_game", "game_id": GID}])
    assert seen.events("spectate_started")[0]["variant"] == "standard"



async def test_release_db_rolls_back_a_failed_transaction_instead_of_raising():
    """Review 2, N-01: after a failed write the commit raises; the action still answers and the socket lives on."""
    from sqlalchemy.exc import PendingRollbackError

    calls: list[str] = []

    class FailedSession:
        def in_transaction(self):
            return True

        async def commit(self):
            calls.append("commit")
            raise PendingRollbackError("the transaction failed earlier")

        async def rollback(self):
            calls.append("rollback")

    ctx = ws_module.ActionContext(user=None, db=FailedSession())  # type: ignore[arg-type]
    await ctx.release_db()
    assert calls == ["commit", "rollback"]


async def test_a_player_who_reopens_the_game_gets_the_chat_so_far(duo):
    """
    Task 44.8 (owner report of 08.12.2026: in a rated game the page reloaded after move 20-30 and the whole dialogue
    was gone - the chat lived only in the page's memory). A player who opens the game again asks for chat_history and
    gets the messages so far - free text and quick phrases, with the sender and the time, oldest first; a spectator
    (or anyone else) is refused like a write: chat_forbidden.
    """
    white, black, watcher = duo
    preset = next(iter(ws_module.CHAT_PRESETS))
    await _run(white, [{"action": "chat_message", "game_id": GID, "text": "good game so far"}])
    await _run(black, [{"action": "chat_message", "game_id": GID, "preset": preset}])

    reopened = await _run(white, [{"action": "chat_history", "game_id": GID}])
    (history,) = reopened.events("chat_history")
    assert history["game_id"] == GID
    assert [(m["sender"], m["text"], m.get("preset")) for m in history["messages"]] == [
        (white.username, "good game so far", None), (black.username, "", preset)]
    assert all(isinstance(m["timestamp"], int) for m in history["messages"])

    stranger = await _run(watcher, [{"action": "chat_history", "game_id": GID}])
    assert stranger.codes() == ["chat_forbidden"]


async def test_a_kid_reopening_the_game_gets_no_free_text_written_before_kid_mode(duo, db_session):
    """
    Task 44.8 (independent review of #715): free text written while both players were adults stays in the server's
    copy; if one of them turns kid mode on in the middle of the game, the history after a reload carries only the quick
    phrases - the same rule as the live chat (kid_mode.free_chat_refusal).
    """
    white, black, _ = duo
    preset = next(iter(ws_module.CHAT_PRESETS))
    await _run(white, [{"action": "chat_message", "game_id": GID, "text": "a grown-up remark"},
                       {"action": "chat_message", "game_id": GID, "preset": preset}])
    kid = await db_session.get(User, black.id)
    kid.kid_mode = True
    await db_session.commit()
    for player in (black, white):
        (history,) = (await _run(player, [{"action": "chat_history", "game_id": GID}])).events("chat_history")
        assert [(m["text"], m.get("preset")) for m in history["messages"]] == [("", preset)]


async def test_a_refusal_rolls_back_instead_of_committing(monkeypatch):
    """
    Task 42.17 (external review of 07.12): release_db committed on every path, the refusals too (error, reject_move,
    internal_error), so whatever a handler had changed before it refused would have been kept. A refusal now rolls the
    transaction back; the player id is read before, since a rollback expires the rows loaded in the session.
    """
    calls: list[str] = []
    sent: list[tuple[int, str]] = []

    class Session:
        def in_transaction(self):
            return True

        async def commit(self):
            calls.append("commit")

        async def rollback(self):
            calls.append("rollback")

    class Player:
        id = 7

    async def send_personal_message(payload, user_id):
        sent.append((user_id, payload["event"]))

    monkeypatch.setattr(ws_module.manager, "send_personal_message", send_personal_message)
    ctx = ws_module.ActionContext(user=Player(), db=Session())  # type: ignore[arg-type]
    await ctx.error("game_not_in_progress")
    await ctx.reject_move(1, {"reason": "illegal_move"})
    assert calls == ["rollback", "rollback"] and sent == [(7, "error"), (7, "error")]
    await ctx.send({"event": "ok"})
    assert calls[-1] == "commit"


# --- a kept game action is answered by its own acknowledgement (cold audit 27.12, task 39.195) -------------------------

@pytest.mark.parametrize("message", [
    {"action": "resign", "game_id": GID},                      # ends the game: game_over, then the acknowledgement
    {"action": "decline_draw", "game_id": GID},                # nothing to decline: ignored, no reply of its own
    {"action": "accept_draw", "game_id": GID},                 # refused: the refusal names the command too
    {"action": "claim_abandoned", "game_id": GID, "claim": "win"},
])
async def test_every_kept_action_with_a_command_id_is_acknowledged(duo, message):
    """
    The client keeps a resignation, an abort, a claim and a draw action until the server answers it, and resends it on
    the next socket (task 39.188). Some have no reply of their own (a decline goes to the opponent; an ignored one is
    silent), so a frame that merely crossed it - the opponent's move, a chat line - used to count as the answer. Now the
    server acknowledges the command itself, whatever the outcome.
    """
    white, _, _ = duo
    socket = await _run(white, [{**message, "command_id": "kept-1"}])
    acks = socket.events("action_ack")
    assert acks == [{"event": "action_ack", "game_id": GID, "command_id": "kept-1"}]
    assert all(m.get("command_id") == "kept-1" for m in socket.events("error"))
    # The acknowledgement comes last: the client sees the outcome (game_over, a refusal) first.
    outcome = [i for i, m in enumerate(socket.sent) if m.get("event") in ("game_over", "error")]
    assert all(i < socket.sent.index(acks[0]) for i in outcome)


async def test_a_kept_action_refused_before_its_handler_names_its_command(duo):
    """A malformed or rate-limited kept action (_reject) echoes its command id too: the client forgets that command."""
    white, _, _ = duo
    socket = await _run(white, [{"action": "resign", "game_id": GID, "command_id": "kept-2", "extra": 1}])
    refusal = socket.events("error")[0]
    assert refusal["code"] == "invalid_message" and refusal["command_id"] == "kept-2"


def test_the_server_and_the_client_keep_the_same_game_actions():
    """
    A kept action the client sends with a command id must be one the server's schema accepts it on (task 39.195): the
    other game actions refuse an unknown field.
    """
    import re
    from pathlib import Path

    from src.api.ws_protocol import KEPT_ACTIONS

    source = (Path(__file__).resolve().parent.parent / "frontend/src/services/gameSocket.ts").read_text(encoding="utf-8")
    block = source.split("export const KEPT_GAME_ACTIONS")[1].split("]);")[0]
    assert set(re.findall(r"\['([a-z_]+)'", block)) == KEPT_ACTIONS


async def test_an_action_without_a_command_id_gets_no_acknowledgement(duo):
    """A client from before 39.195 sends none: nothing changes for it."""
    white, _, _ = duo
    socket = await _run(white, [{"action": "decline_draw", "game_id": GID}])
    assert not socket.events("action_ack") and not socket.events("error")
