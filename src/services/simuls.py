"""
Simultaneous exhibitions (task 17.2, owner decision 28.11.2026): one host plays several players at once, each on a
board of their own. A simul is built on the correspondence engine (src/services/correspondence.py): every board is a
correspondence_games row with simul_id and no deadline (days_per_move NULL), so the host may play many games at once and
moves on any board when they like, as a master walks from board to board.

Flow. The host opens a simul (the host's colour on every board, the number of boards from MIN_BOARDS to MAX_BOARDS);
players join while it is open and may leave. The host starts it with at least one player: a board is created for each
player and the players get a notification (simul_started). A board ends like any correspondence game - on the board, by
resignation or a draw by agreement - with no loss on time; the simul is finished when its last board ends
(correspondence._finish). A board has no deadline, so a player who vanished would keep the host's simul running for good
(and the host could not open another): the host may end a running simul, and every board still being played is drawn
(finish; owner decision of 13.12.2026, task 45.17 B-6). The host page shows every board (the position, whose move,
the result) and the host's score; a board opens on the correspondence game page.

Openness (CLAUDE.md, invariant 7): anyone signed in may host or join; only a block between the host and the player
closes joining (simul_join_closed, or contact_you_blocked to the one who blocked). A host keeps one simul open or
running at a time. Tables simuls and simul_entries
(src/models/correspondence.py); routes src/api/simuls.py.

Concurrency (task 45.5): every change of one simul - join, leave, start, cancel - reads it with its row locked
(_simul(lock=True), PostgreSQL FOR UPDATE), so a double click on Start, a join racing the start or two joins for the last
place see each other's result; opening a simul locks the host's users row, so two at once open one. Ending a running
simul locks its boards first and the simul after them, the order of a player's move that ends a board, so an end racing
a move waits for it instead of deadlocking, and a second end finds nothing left to end.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.core.types import JsonObject
from src.models.correspondence import CorrespondenceGame, Simul, SimulEntry
from src.models.game_outcome import GameResult
from src.models.user import User
from src.services import account_state, contact_rules, correspondence, correspondence_rules, notifications

# How many boards a host may play at once (chosen when the simul is opened).
MIN_BOARDS = 2
MAX_BOARDS = 30
# How many open and running simuls the list shows, newest first.
LIST_SHOWN = 30


def _now() -> datetime:
    return datetime.now(UTC)


async def _simul(db: AsyncSession, simul_id: int, *, lock: bool = False) -> Simul:
    """
    The simul by id, or simul_not_found. lock: read it fresh with its row locked until the transaction ends - every
    change of a simul takes this lock first (module docstring). Pending changes are flushed before that re-read, which
    would drop them otherwise (sessions do not autoflush, task 39.150): finish locks the simul after its last drawn
    board may have closed it (correspondence._close_simul_if_done), and the lock order stays boards, then the simul.
    There finish raises the closer's FOR NO KEY UPDATE (task 39.144) to FOR UPDATE, which waits for any other key-share
    on the row - safe only because finish already holds every active board, so no other closer is between its board and
    the simul: lock the boards first in any new path that does the same.
    """
    if lock:
        await db.flush()
        simul: Simul | None = (await db.execute(
            select(Simul).where(Simul.id == simul_id).with_for_update(),
            execution_options={"populate_existing": True})).scalar_one_or_none()
    else:
        simul = await db.get(Simul, simul_id)
    if simul is None:
        raise DomainError("simul_not_found")
    return simul


async def _entries(db: AsyncSession, simul_id: int) -> list[SimulEntry]:
    return list((await db.execute(select(SimulEntry).where(SimulEntry.simul_id == simul_id)
                                  .order_by(SimulEntry.id))).scalars().all())


async def _open_simul_of(db: AsyncSession, host_id: int) -> int | None:
    """The id of the host's open or running simul, if any (a host keeps one at a time)."""
    found: int | None = await db.scalar(select(Simul.id).where(Simul.host_id == host_id,
                                                                Simul.status.in_(("open", "running"))))
    return found


async def create(db: AsyncSession, host: User, *, boards: int, host_color: str) -> JsonObject:
    """Open a simul; the host may have only one that is open or running."""
    if not MIN_BOARDS <= boards <= MAX_BOARDS:
        raise DomainError("simul_boards_invalid", min=MIN_BOARDS, max=MAX_BOARDS)
    # The host's row lock makes "has none open, then opens one" atomic for one host (FOR NO KEY UPDATE, task 39.125: it
    # still orders two opens, and an insert that only refers to the host does not wait for it).
    await db.execute(select(User.id).where(User.id == host.id).with_for_update(key_share=True))
    if await _open_simul_of(db, host.id) is not None:
        raise DomainError("simul_limit")
    simul = Simul(host_id=host.id, host_color=host_color, max_boards=boards, status="open")
    db.add(simul)
    await db.commit()
    return await view(db, simul, host)


async def listing(db: AsyncSession, viewer: User) -> list[JsonObject]:
    """Open and running simuls, newest first, as cards (host, boards taken of the maximum, whether the viewer is in)."""
    rows = (await db.execute(select(Simul).where(Simul.status.in_(("open", "running")))
                             .order_by(Simul.id.desc()).limit(LIST_SHOWN))).scalars().all()
    return [await _card(db, simul, viewer) for simul in rows]


async def _card(db: AsyncSession, simul: Simul, viewer: User) -> JsonObject:
    host = await db.get(User, simul.host_id)
    entries = await _entries(db, simul.id)
    return {"id": simul.id, "host": host.username if host else None, "host_color": simul.host_color,
            "max_boards": simul.max_boards, "players": len(entries), "status": simul.status,
            "is_host": simul.host_id == viewer.id, "joined": any(e.user_id == viewer.id for e in entries)}


async def view(db: AsyncSession, simul: Simul, viewer: User) -> JsonObject:
    """
    The simul page: the card, the players who joined (while open), the boards (once started) with the position,
    whose move and the result, the host's score and the viewer's own board.
    """
    card = await _card(db, simul, viewer)
    names: dict[int, str | None] = {}
    for entry in await _entries(db, simul.id):
        user = await db.get(User, entry.user_id)
        names[entry.user_id] = user.username if user else None
    entrants = list(names.values())
    boards = []
    score = 0.0
    my_game = None
    rows = (await db.execute(select(CorrespondenceGame).where(CorrespondenceGame.simul_id == simul.id)
                             .order_by(CorrespondenceGame.id))).scalars().all()
    for game in rows:
        opponent_id = game.black_id if simul.host_color == "white" else game.white_id
        if opponent_id not in names:
            opponent = await db.get(User, opponent_id)
            names[opponent_id] = opponent.username if opponent else None
        board = correspondence_rules.board_of(game.moves)
        boards.append({"game_id": game.id, "opponent": names[opponent_id], "fen": game.fen,
                       "turn": correspondence_rules.side_to_move(board), "status": game.status, "result": game.result})
        if game.result is not None:
            score += _host_points(game.result, simul.host_color)
        if opponent_id == viewer.id:
            my_game = game.id
    return {**card, "entrants": entrants if simul.status == "open" else [], "boards": boards,
            "score": score, "finished_boards": sum(1 for b in boards if b["status"] == "finished"),
            "my_game_id": my_game, "min_boards": MIN_BOARDS, "max_boards_allowed": MAX_BOARDS}


def _host_points(result: str, host_color: str) -> float:
    """The host's points for one finished board: 1 for a win, 1/2 for a draw."""
    if result == GameResult.DRAW:
        return 0.5
    return 1.0 if (result == GameResult.WHITE_WINS) == (host_color == "white") else 0.0


async def get(db: AsyncSession, simul_id: int, viewer: User) -> JsonObject:
    return await view(db, await _simul(db, simul_id), viewer)


async def join(db: AsyncSession, user: User, simul_id: int) -> JsonObject:
    """Join an open simul (a repeated join changes nothing)."""
    simul = await _simul(db, simul_id, lock=True)
    if simul.status != "open":
        raise DomainError("simul_not_open")
    if simul.host_id == user.id:
        raise DomainError("own_simul")
    entries = await _entries(db, simul.id)
    if any(e.user_id == user.id for e in entries):
        return await view(db, simul, user)
    if len(entries) >= simul.max_boards:
        raise DomainError("simul_full", max=simul.max_boards)
    refusal = await contact_rules.block_refusal(db, user.id, simul.host_id, "simul_join_closed")
    if refusal is not None:
        raise DomainError(refusal)
    db.add(SimulEntry(simul_id=simul.id, user_id=user.id))
    await db.commit()
    return await view(db, simul, user)


async def leave(db: AsyncSession, user: User, simul_id: int) -> JsonObject:
    """Leave a simul that has not started yet."""
    simul = await _simul(db, simul_id, lock=True)
    if simul.status != "open":
        raise DomainError("simul_not_open")
    entry = await db.scalar(select(SimulEntry).where(SimulEntry.simul_id == simul.id, SimulEntry.user_id == user.id))
    if entry is not None:
        await db.delete(entry)
        await db.commit()
    return await view(db, simul, user)


async def _host_simul(db: AsyncSession, host: User, simul_id: int) -> Simul:
    """The host's own open simul, locked for the change (start, cancel)."""
    simul = await _simul(db, simul_id, lock=True)
    if simul.host_id != host.id:
        raise DomainError("simul_host_only")
    if simul.status != "open":
        raise DomainError("simul_not_open")
    return simul


async def start(db: AsyncSession, host: User, simul_id: int) -> JsonObject:
    """
    The host starts: one board per player, the host's colour on all of them; the players are told. An entrant with a
    block between them and the host in either direction - set after they joined, which join refuses - leaves the simul
    instead of getting a board (cold audit 23.12.2026, task 39.147: join checked blocks, start did not). So does an
    entrant whose account is closed: the host's and the entrants' accounts are read open under their account locks first
    (task 39.218), so a closing still running waits for the boards' commit and then refuses with
    account_in_correspondence. A host closing their own account meanwhile is answered simul_not_found: the simul stays
    until the purge cancels it (account._leave_shared), but its host is signed out everywhere already.
    """
    simul = await _host_simul(db, host, simul_id)
    entries = await _entries(db, simul.id)
    open_ids = await account_state.lock_open_accounts(db, [host.id, *(entry.user_id for entry in entries)])
    if host.id not in open_ids:
        raise DomainError("simul_not_found")
    leaving = await contact_rules.blocked_among(db, host.id, [entry.user_id for entry in entries])
    leaving |= {entry.user_id for entry in entries if entry.user_id not in open_ids}
    staying = [entry for entry in entries if entry.user_id not in leaving]
    if not staying:
        raise DomainError("simul_empty")   # nothing is deleted: the simul stays open with its entries as they were
    for entry in entries:
        if entry.user_id in leaving:
            await db.delete(entry)
    entries = staying
    start_fen = correspondence_rules.board_of("").fen()
    for entry in entries:
        white, black = (host.id, entry.user_id) if simul.host_color == "white" else (entry.user_id, host.id)
        db.add(CorrespondenceGame(white_id=white, black_id=black, days_per_move=None, simul_id=simul.id,
                                  fen=start_fen, status="active", turn_deadline=None))
    simul.status, simul.started_at = "running", _now()
    await db.flush()
    sent = []
    # The host is named even to an entrant a child host does not follow: the board just made is the entrant's own game
    # with the host, and the players always see their game (api/correspondence.get_game; task 44.12 review).
    for entry in entries:
        note = await notifications.record(db, entry.user_id, "simul_started",
                                          {"simul_id": simul.id, "host": host.username}, commit=False,
                                          actor_id=host.id)
        if note is not None:
            sent.append((entry.user_id, note))
    await db.commit()
    for user_id, notification in sent:
        await notifications.deliver(user_id, notification)
    return await view(db, simul, host)


async def cancel(db: AsyncSession, host: User, simul_id: int) -> None:
    """The host cancels a simul that has not started (its entries go with it)."""
    simul = await _host_simul(db, host, simul_id)
    for entry in await _entries(db, simul.id):
        await db.delete(entry)
    await db.delete(simul)
    await db.commit()


async def finish(db: AsyncSession, host: User, simul_id: int) -> JsonObject:
    """
    The host ends a running simul: the boards still being played are drawn (correspondence.draw_simul_boards) and the
    simul is finished, so the host may open the next one. Refusals: simul_not_found, simul_host_only, simul_not_running
    (not started yet, or already finished - also the second of two ends at once).
    """
    simul = await _simul(db, simul_id)
    if simul.host_id != host.id:
        raise DomainError("simul_host_only")
    if simul.status != "running":
        raise DomainError("simul_not_running")
    drawn, outbox = await correspondence.draw_simul_boards(db, simul.id)
    simul = await _simul(db, simul_id, lock=True)
    if drawn == 0 and simul.status != "running":
        await db.rollback()
        raise DomainError("simul_not_running")
    simul.status, simul.finished_at = "finished", simul.finished_at or _now()
    await db.commit()
    await outbox.send()
    return await view(db, simul, host)
