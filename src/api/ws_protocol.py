# --- FILE: src/api/ws_protocol.py ---
"""
The game WebSocket protocol (task 35.9): one schema per client action, the protocol version, the half-move number.

Pure rules, no database or network: src/api/websockets.py calls parse_action() on every message before the handler
runs, and the handler receives only the fields of its schema (unknown fields, wrong types and values out of range are
refused here, not deep inside a handler).

Rules:
* every message is {"action": name, "v": version, ...fields}; the fields of each action are its model in
  ACTION_SCHEMAS (extra="forbid", strict types, length and range limits);
* ``v`` is the client's protocol version. A message without it is a client from before 35.9 (version 1): it is still
  served, so an open tab keeps working until the page reloads; version 2 (PROTOCOL_VERSION) also requires the
  half-move number ``ply`` (src/services/game_engine.fen_ply) and the command id of a move;
* a move is UCI only (``e2e4``, ``e7e8q``, Fischer-chess castling as king-takes-rook ``e1h1``); SAN is not accepted;
* a refusal is a ProtocolError with a code from src/core/errors.py (unknown_action, invalid_message) and the offending
  field - the handler is not called.

The server tells the client its version in the "connected" event; the client side is
frontend/src/services/wsProtocol.ts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

# The version this server speaks; it is sent in the "connected" event. Messages without "v" are version 1.
PROTOCOL_VERSION = 2
LEGACY_PROTOCOL_VERSION = 1

# Limits of the message fields: they keep garbage out of Redis keys, logs and the database.
MAX_ID = 2**53 - 1                  # the largest integer a browser sends exactly
# A wire bound, above the real limit: matchmaker.MAX_BASE_TIME_MS (3 hours) refuses a longer control
# (invalid_time_control).
MAX_BASE_TIME_MS = 4 * 3600 * 1000
MAX_INCREMENT_MS = 180 * 1000       # the largest increment: 3 minutes
MAX_RATING = 4000                   # rating bounds of a lobby challenge
MAX_CODE_CHARS = 64                 # an invitation code, a command id
MAX_OPTION_CHARS = 32               # colour, odds and variant names (the values are checked by matchmaker)
MAX_CHAT_TEXT_CHARS = 500           # the raw chat text; the handler keeps the first CHAT text limit of characters
MAX_THINK_TIME_MS = 24 * 3600 * 1000
MAX_FIELD_NAME_CHARS = 32           # the field or action name echoed back in a refusal

# A UCI move: from-square, to-square and an optional promotion piece.
UCI_MOVE_PATTERN = r"^[a-h][1-8][a-h][1-8][qrbn]?$"

Id = Annotated[int, Field(strict=True, ge=1, le=MAX_ID)]
# The longest lobby challenge ticket taken (matchmaker.challenge_ticket makes 24 hex characters; task 39.214a), and its
# alphabet: lowercase hex only - nothing else is a ticket (the comparison itself, constant_time.same, takes any text).
TICKET_MAX_CHARS = 64
TICKET_PATTERN = r"^[0-9a-f]+$"
# The terms of a lobby challenge, shared with its HTTP twin (profile.QueueJoinRequest, audit 39.85): both channels
# store the same challenge in Redis, so both take the same bounds.
BaseTimeMs = Annotated[int, Field(ge=0, le=MAX_BASE_TIME_MS)]
IncrementMs = Annotated[int, Field(ge=0, le=MAX_INCREMENT_MS)]
LobbyRating = Annotated[int, Field(ge=0, le=MAX_RATING)]
NonNegativeInt = Annotated[int, Field(strict=True, ge=0, le=MAX_ID)]


class _Message(BaseModel):
    """The common part of every action: strict types, no unknown fields, the protocol version."""
    model_config = ConfigDict(extra="forbid", strict=True)

    v: Annotated[int, Field(ge=LEGACY_PROTOCOL_VERSION, le=1000)] | None = None

    @property
    def version(self) -> int:
        return self.v if self.v is not None else LEGACY_PROTOCOL_VERSION


class _GameAction(_Message):
    """An action on one game by its id."""
    game_id: Id


class JoinQueue(_Message):
    base_time_ms: BaseTimeMs = 180_000
    increment_ms: IncrementMs = 0
    min_rating: LobbyRating | None = None
    max_rating: LobbyRating | None = None
    rated: bool = True


class LeaveQueue(_Message):
    pass


class AcceptChallenge(_Message):
    """A lobby challenge to accept: by its ticket (task 39.214a), or by the challenger's id (clients loaded before)."""
    target_user_id: Id | None = None
    ticket: Annotated[str, Field(min_length=1, max_length=TICKET_MAX_CHARS, pattern=TICKET_PATTERN)] | None = None

    @model_validator(mode="after")
    def _one_handle(self) -> AcceptChallenge:
        if (self.target_user_id is None) == (self.ticket is None):
            raise ValueError("target_user_id or ticket")
        return self


class CreateInvite(_Message):
    base_time_ms: Annotated[int, Field(ge=0, le=MAX_BASE_TIME_MS)] = 180_000
    increment_ms: Annotated[int, Field(ge=0, le=MAX_INCREMENT_MS)] = 2_000
    color_pref: Annotated[str, Field(max_length=MAX_OPTION_CHARS)] = "random"
    rated: bool = True
    odds_kind: Annotated[str, Field(max_length=MAX_OPTION_CHARS)] = ""
    odds_giver: Annotated[str, Field(max_length=MAX_OPTION_CHARS)] = "creator"
    variant: Annotated[str, Field(max_length=MAX_OPTION_CHARS)] = "standard"


class AcceptInvite(_Message):
    code: Annotated[str, Field(min_length=1, max_length=MAX_CODE_CHARS)]


class Pong(_Message):
    """The answer to the server's "ping" (task 35.9a): the nonce it carried."""
    n: Annotated[str, Field(min_length=1, max_length=MAX_OPTION_CHARS)]


class Board(_Message):
    """The tab shows a board where a game is played (on) or left it (task 45.13, connection_manager.set_board)."""
    on: bool


class LeaveSpectate(_Message):
    """Without game_id - stop watching every game."""
    game_id: Id | None = None


class ChatMessage(_GameAction):
    """Own text or a quick phrase code (preset); which presets exist is checked by the handler."""
    text: Annotated[str, Field(max_length=MAX_CHAT_TEXT_CHARS)] = ""
    preset: Annotated[str, Field(min_length=1, max_length=MAX_OPTION_CHARS)] | None = None


class MakeMove(_GameAction):
    """
    A move. ``ply`` is the half-move number of the position the move is made from (game_engine.fen_ply of its FEN);
    together with ``state_version`` it rejects a move made on a stale board. Version 2 requires ``ply`` and
    ``command_id`` (the key that makes a resent move apply once).
    """
    move: Annotated[str, Field(pattern=UCI_MOVE_PATTERN)]
    command_id: Annotated[str, Field(min_length=1, max_length=MAX_CODE_CHARS)] | None = None
    state_version: NonNegativeInt | None = None
    ply: NonNegativeInt | None = None
    time_taken_ms: Annotated[float, Field(ge=0, le=MAX_THINK_TIME_MS)] | None = None
    window_blurred: bool = False
    is_premove: bool = False

    @model_validator(mode="after")
    def _version_two_fields(self) -> MakeMove:
        if self.version >= PROTOCOL_VERSION:
            if self.ply is None:
                raise ValueError("ply")
            if self.command_id is None:
                raise ValueError("command_id")
        return self


class _KeptAction(_GameAction):
    """
    A game action the client keeps until answered and resends on the next socket (task 39.188). ``command_id`` names it:
    the server echoes it in a refusal and acknowledges the action with action_ack whatever the outcome (cold audit 27.12,
    task 39.195) - some of these actions have no reply of their own, so a frame that merely crossed one is no answer.
    Optional: a client from before 39.195 sends none and gets no acknowledgement.
    """
    command_id: Annotated[str, Field(min_length=1, max_length=MAX_CODE_CHARS)] | None = None


# The kept game actions (the client's KEPT_GAME_ACTIONS, frontend/src/services/gameSocket.ts).
KEPT_ACTIONS = frozenset({"resign", "abort_game", "claim_abandoned", "offer_draw", "accept_draw", "decline_draw"})


class ClaimAbandoned(_KeptAction):
    """The opponent left: claim a win or a draw (task 41.4; when it is allowed - game_state.abandon_claim)."""
    claim: Literal["win", "draw"]


ACTION_SCHEMAS: dict[str, type[_Message]] = {
    "join_queue": JoinQueue,
    "leave_queue": LeaveQueue,
    "accept_challenge": AcceptChallenge,
    "create_invite": CreateInvite,
    "accept_invite": AcceptInvite,
    "spectate_game": _GameAction,
    "leave_spectate": LeaveSpectate,
    "chat_message": ChatMessage,
    "chat_history": _GameAction,
    "make_move": MakeMove,
    "pong": Pong,
    "board": Board,
    "claim_abandoned": ClaimAbandoned,
    **{name: _KeptAction for name in KEPT_ACTIONS - {"claim_abandoned"}},
    **{name: _GameAction for name in ("berserk", "offer_rematch", "accept_rematch", "decline_rematch")},
}


@dataclass
class ProtocolError(Exception):
    """A refused message: an error code from src/core/errors.py and its parameters."""
    code: str
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class ParsedAction:
    """A message that passed its schema: the action name and its fields (unset optional fields are left out)."""
    name: str
    fields: dict[str, Any]
    version: int


def parse_action(data: dict[str, Any], *, allow_legacy: bool = True) -> ParsedAction:
    """
    Checks one decoded message against the schema of its action. Raises ProtocolError: unknown_action for an action
    the server does not know, invalid_message (with the action and the first offending field) for anything else.
    allow_legacy=False (the feature flag ws_protocol_v1_clients switched off) refuses a message without a version.
    """
    name = data.get("action")
    schema = ACTION_SCHEMAS.get(name) if isinstance(name, str) else None
    if schema is None or not isinstance(name, str):
        raise ProtocolError("unknown_action", {"action": str(name)[:MAX_FIELD_NAME_CHARS]})
    payload = {key: value for key, value in data.items() if key != "action"}
    try:
        message = schema.model_validate(payload)
    except ValidationError as err:
        raise ProtocolError("invalid_message", {"action": name, "field": _first_field(err)}) from None
    if message.version < PROTOCOL_VERSION and not allow_legacy:
        raise ProtocolError("invalid_message", {"action": name, "field": "v"})
    return ParsedAction(name, message.model_dump(exclude_none=True, exclude={"v"}), message.version)


def _first_field(err: ValidationError) -> str:
    """The name of the first field that failed: from its location, or from a whole-message check (MakeMove)."""
    first = err.errors()[0]
    if first["loc"]:
        return str(first["loc"][0])[:MAX_FIELD_NAME_CHARS]
    ctx_error = first.get("ctx", {}).get("error")
    return str(ctx_error)[:MAX_FIELD_NAME_CHARS] if ctx_error else "message"

