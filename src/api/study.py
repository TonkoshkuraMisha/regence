# --- FILE: src/api/study.py ---
"""
Joint review and a coaching session (task 17.3): the room (src/services/study_room.py) and the club materials.

Kid mode (src/services/kid_mode.py): a kid sees the board and the arrows, but the room chat is neither shown to them (an
empty list) nor open for writing (chat_kid_mode); a kid host asks a move question without a prompt or options, since
those are text the room reads (task 39.62). A kid reads the host's question text only from a host the kid follows - the
site's one rule of trust for a child (owner decision 9.1); from anyone else the question comes without its text
(text_hidden: the client shows "Find the move" / numbered options) and the kid still answers it (task 43.2). The names in
the room (host, present players, answers, chat authors) of a child the viewer may not see are masked as in the site's
tables (kid_mode.mask_hidden_players).
Blocks (task 39.92, as every other channel): a block between a participant and the host closes the room to that
participant - a poll, a chat line or an answer is study_room_not_found, which does not reveal the block, or
contact_you_blocked to the one who blocked the host - checked before the room marks them present (a refused poll also
drops them from those present); the host has no other way to remove a participant. Two participants with a block
between them stay in the room but do not read each other's chat lines, and the host gets no answer of a player with a
block between them (contact_rules.blocked_among, as the arena chat). The list of those present is not filtered, as an
arena's is not.
Club materials (/study/materials): the rules and limits are src/services/study_materials.py (task 39.240: at most
MAX_MATERIALS per owner, a delete route frees a place).
No pool connection across Redis (task 39.244, as the arena chat in 39.236): the room lives in Redis, where a write is a
WATCH/MULTI loop that can retry and sleep. Every room route ends its read transaction (end_reads) before it calls
study_room, and the block check ends it again before the room goes on; the reads after the room (_shown) open a short
new one. A class answering at once would otherwise hold a pool connection for each student while Redis is slow.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, Strict
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.api.rate_limit import rate_limit
from src.api.route_params import BodyInt, RowId
from src.core.errors import ApiError, DomainError
from src.core.public_ids import MAX_NUMERIC_ID
from src.core.types import JsonObject
from src.db.session import end_reads, get_db
from src.models.study import StudyMaterial
from src.models.user import User
from src.services import civility, contact_rules, kid_mode, moderation
from src.services import study_materials as materials
from src.services import study_room as room

router = APIRouter(dependencies=[Depends(rate_limit("study", "RATE_LIMIT_PUZZLES"))])

# Where the room names a player: the host, those present, the answers (host only) and the chat lines.
_ROOM_NAME_KEYS = ("host", "participants", "name", "from")
_CODES = {"study_room_not_found": status.HTTP_404_NOT_FOUND, "study_host_only": status.HTTP_403_FORBIDDEN,
          "chat_kid_mode": status.HTTP_403_FORBIDDEN, "contact_you_blocked": status.HTTP_403_FORBIDDEN,
          "writing_banned": status.HTTP_403_FORBIDDEN, "study_room_full": status.HTTP_409_CONFLICT,
          "study_materials_full": status.HTTP_409_CONFLICT}


async def _shown(db: AsyncSession, user: User, data: JsonObject) -> JsonObject:
    """
    The room as this player may see it (every answer carries the whole room, not only the poll - task 39.15): no chat
    line or answer of a player with a block between them and the viewer (task 39.92; the author's id never leaves); a child
    gets no chat and, from a host the child does not follow, the question without its text (task 43.2); the name of a
    child the viewer may not see is masked wherever the room shows one. host_id never leaves the server.
    """
    host_id = data.pop("host_id", None)
    chat = data.get("chat", [])
    # The host's answers are keyed by the player's id (study_room.answer) until they are re-keyed by position below.
    authors = {line["from_id"] for line in chat} | {int(player) for player in data.get("answers", {})}
    blocked = await contact_rules.blocked_among(db, user.id, authors - {user.id, None})
    data["chat"] = [{k: v for k, v in line.items() if k != "from_id"} for line in chat if line["from_id"] not in blocked]
    if "answers" in data:
        data["answers"] = {player: item for player, item in data["answers"].items() if int(player) not in blocked}
    if kid_mode.is_kid(user):
        data = {**data, "chat": []}
        question = data.get("question")
        if question and host_id != user.id and not await contact_rules.follows(db, user.id, host_id):
            options = question.get("options")
            data["question"] = {**question, "prompt": "", "text_hidden": True,
                                **({"options": ["" for _ in options]} if options is not None else {})}
    if "answers" in data:
        # Keyed by position, not by the player's id: a masked child keeps no stable handle in the host's view.
        data["answers"] = {str(i): item for i, item in enumerate(data["answers"].values())}
    # Only the parts that name players (not the board: an arrow's "from" is a square) - masked in place.
    names: JsonObject = {key: data[key] for key in ("host", "participants", "chat", "answers") if key in data}
    await kid_mode.mask_hidden_players(db, user.id, names, name_keys=_ROOM_NAME_KEYS)
    data["host"] = names["host"]
    if names.get("host_hidden"):
        data["host_hidden"] = True
    return data


async def _refuse_blocked(db: AsyncSession, user: User, host_id: int) -> None:
    """
    Task 39.92: a block between a participant and the host closes the room to the participant - study_room_not_found
    (the block stays unsaid) or contact_you_blocked to the one who blocked the host. The host is never refused.
    """
    if host_id == user.id:
        return
    refusal = await contact_rules.block_refusal(db, user.id, host_id, "study_room_not_found")
    await end_reads(db)                              # the room goes on to Redis next (task 39.244)
    if refusal is not None:
        raise DomainError(refusal)


async def _admit(db: AsyncSession, user: User, code: str) -> None:
    """_refuse_blocked before a participant writes (a chat line, an answer); the poll runs it on the room it loads."""
    await end_reads(db)                              # the signed-in user's read, before Redis (task 39.244)
    await _refuse_blocked(db, user, await room.host_of(code))


def _http(exc: DomainError) -> HTTPException:
    return exc.to_http(_CODES.get(exc.code, status.HTTP_400_BAD_REQUEST))


class BoardIn(BaseModel):
    fen: str = Field(..., max_length=120)
    last_move: str | None = Field(None, max_length=5)
    # dict[str, Any], not the JsonObject alias, in request models: the alias would become a named OpenAPI schema.
    arrows: list[dict[str, Any]] = Field(default_factory=list, max_length=room.MAX_ARROWS)
    highlights: list[dict[str, Any]] = Field(default_factory=list, max_length=room.MAX_HIGHLIGHTS)
    ghost: dict[str, Any] | None = None


class ChatIn(BaseModel):
    text: str = Field(..., max_length=room.MAX_TEXT)


# A choice's index or an answer as a whole JSON number (not "1" or 1.0), within PostgreSQL's INTEGER (task 39.95).
StrictBodyInt = Annotated[BodyInt, Strict()]


class QuestionIn(BaseModel):
    kind: str = Field(..., pattern="^(move|choice)$")
    prompt: str = Field("", max_length=room.MAX_TEXT)
    options: list[str] = Field(default_factory=list, max_length=room.MAX_OPTIONS)
    # A choice's index, or the right moves in UCI - as many as a position can have legal moves (task 39.93).
    correct: StrictBodyInt | Annotated[list[Annotated[str, Field(max_length=5)]], Field(max_length=room.MAX_CORRECT_MOVES)]
    seconds: int = Field(60, ge=10, le=600)


class AnswerIn(BaseModel):
    # A choice's index or a UCI move - the service checks it against the question and the board (task 39.62).
    answer: StrictBodyInt | Annotated[str, Field(max_length=5)]


class MaterialIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=80)
    lesson: dict[str, Any]


@router.post("", response_model=None, status_code=status.HTTP_201_CREATED)
async def create_room(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    await end_reads(db)
    return await _shown(db, user, await room.create(user.id, user.username))


@router.get("/materials", response_model=None)
async def my_materials(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)) -> JsonObject:
    return {"materials": await materials.titles(db, user.id), "max": materials.MAX_MATERIALS}


@router.post("/materials", response_model=None, status_code=status.HTTP_201_CREATED)
async def save_material(payload: MaterialIn, db: AsyncSession = Depends(get_db),
                        user: User = Depends(get_current_user)) -> JsonObject:
    """A session as a lesson in the school format (task 14.1) - the material of the host's club."""
    if not materials.lesson_fits(payload.lesson):
        raise ApiError(400, "study_bad_material", max=materials.MAX_STEPS)
    try:
        material = await materials.save(db, user.id, payload.title, payload.lesson)
    except DomainError as exc:
        raise _http(exc) from None
    await db.commit()
    return {"id": material.id, "title": material.title}


@router.delete("/materials/{material_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_material(material_id: RowId, db: AsyncSession = Depends(get_db),
                          user: User = Depends(get_current_user)) -> None:
    """Deletes the player's own material (task 39.240: the place it frees counts towards MAX_MATERIALS)."""
    if not await materials.remove(db, user.id, material_id):
        raise ApiError(404, "study_material_not_found")
    await db.commit()


@router.get("/materials/{material_id}", response_model=None)
async def get_material(material_id: RowId, db: AsyncSession = Depends(get_db),
                       user: User = Depends(get_current_user)) -> JsonObject:
    material = await db.get(StudyMaterial, material_id)
    if material is None or material.owner_id != user.id:
        raise ApiError(404, "study_material_not_found")
    return {"id": material.id, "title": material.title, "lesson": material.lesson}


@router.get("/{code}", response_model=None)
async def poll_room(code: str, response: Response, since: int = Query(0, ge=0, le=MAX_NUMERIC_ID),
                    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject | None:
    """The room state; version unchanged - 204 without a body (participants poll once a second)."""
    try:
        await end_reads(db)
        data = await room.poll(code, user.id, user.username, since,
                               admit=lambda host_id: _refuse_blocked(db, user, host_id))
    except DomainError as exc:
        raise _http(exc) from None
    if data is None:
        response.status_code = status.HTTP_204_NO_CONTENT
        return None
    return await _shown(db, user, data)


@router.put("/{code}/board", response_model=None)
async def set_board(code: str, payload: BoardIn, user: User = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        await end_reads(db)
        return await _shown(db, user, await room.set_board(code, user.id, payload.model_dump()))
    except DomainError as exc:
        raise _http(exc) from None


@router.post("/{code}/chat", response_model=None)
async def chat(code: str, payload: ChatIn, user: User = Depends(get_current_user),
               db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        kid_mode.ensure_not_kid(user, "chat_kid_mode")
        # The same rules as every other chat (task 39.15): a moderator's chat ban, and no insult (no hold here - the room
        # chat is not stored, so an insulting line is refused with text_offensive and can be rewritten).
        moderation.ensure_may_write(user)
        civility.refuse_offensive(payload.text)
        await _admit(db, user, code)
        return await _shown(db, user, await room.say(code, user.id, user.username, payload.text))
    except DomainError as exc:
        raise _http(exc) from None


@router.post("/{code}/question", response_model=None)
async def ask(code: str, payload: QuestionIn, user: User = Depends(get_current_user),
              db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        # A question is read by the whole room: the same ban and insult filter as the room chat (task 46.9).
        moderation.ensure_may_write(user)
        if payload.prompt.strip() or payload.options:
            # A child writes no text others read (task 39.62, like the room chat): a move question without a prompt only.
            kid_mode.ensure_not_kid(user, "chat_kid_mode")
        civility.refuse_offensive(payload.prompt, *payload.options)
        await end_reads(db)
        return await _shown(db, user, await room.ask(code, user.id, payload.model_dump()))
    except DomainError as exc:
        raise _http(exc) from None


@router.post("/{code}/answer", response_model=None)
async def answer(code: str, payload: AnswerIn, user: User = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        await _admit(db, user, code)
        return await _shown(db, user, await room.answer(code, user.id, user.username, payload.answer))
    except DomainError as exc:
        raise _http(exc) from None


@router.post("/{code}/reveal", response_model=None)
async def reveal(code: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> JsonObject:
    try:
        await end_reads(db)
        return await _shown(db, user, await room.reveal(code, user.id))
    except DomainError as exc:
        raise _http(exc) from None
