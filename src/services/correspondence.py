"""
Correspondence games (task 17.2, owner decision 28.11.2026): a game where each move is due within the chosen number of
days. Rules without a database are in correspondence_rules.py, the tables in src/models/correspondence.py, the routes in
src/api/correspondence.py.

Flow. A player challenges someone by name, or opens a challenge for anyone, with the days per move (DAYS_PER_MOVE) and
a colour. Accepting creates the game; White moves first and the deadline runs from the start. Every move is checked on
the server against the stored line and resets the deadline of the other side. The game ends on the board (mate,
stalemate, repetition, 50 moves, insufficient material), by resignation, by an accepted draw offer, or on time: the
scheduled task expire_overdue gives a loss to the side that missed its deadline (a draw if the opponent cannot mate);
a passed deadline is final even before that task runs: a player's action or a vacation booking ends such a game on
time first (_active_for, start_vacation; cold audit 03.12.2026, task 39.3).
At the end a finished copy goes to games (unrated, Site "Regence Correspondence"), so the game is in both players'
archives and can be reviewed like any other.

Deadlines and time off (task 35.19). The side to move is reminded once per deadline, a day before it (12 hours in
one-day games; remind_due, scheduled). A player may book a vacation - VACATION_DAYS_PER_YEAR whole days a calendar
year (owner decision 03.12.2026) - with start_vacation: their running deadlines move by its length, and a deadline that
would start during it starts when it ends (rules.deadline_after); it cannot be cut short.

The opponent learns of a challenge, an accepted challenge, a move and the end by a notification (notifications.py, kinds
correspondence_*); the game page also polls. Openness (CLAUDE.md, invariant 7): anyone may challenge anyone; only a
block between the two players (direct_messages blocks) closes challenges, and a closed account or a bot cannot be
challenged. A challenge by name is a personal invitation (contact_rules.invite_refusal: blocks, and a child in kid mode
only with a player the child follows), checked when it is sent and again when it is accepted (task 39.164, as direct
challenges do, task 51.5): kid mode turned on, or a child who stopped following, since it was sent closes it
(challenge_closed). An open challenge is public, like a lobby seek: only a block closes it. Correspondence games are
casual (no rating); still a person sits on the other side, so the engine routes refuse the current position of a game
the player is playing (active_positions, read by src/api/fair_play.py; owner decision of 26.12.2026, task 48.37).

Limits (MAX_ACTIVE_GAMES, MAX_PENDING_CHALLENGES, one waiting challenge per addressee) are checked under the players'
row locks (_lock_players, task 39.57), so parallel requests are counted one after another; the unique index
uq_correspondence_challenges_pair keeps the last one in the database too.

Simul boards (src/services/simuls.py) are rows of the same table with simul_id and no deadline (days_per_move NULL):
moves, draws and resignation work the same way; they are not in the correspondence lists and limits, their archive
copy has Site "Regence Simul", and the simul is finished when its last board ends - the board that ends locks the simul
before it counts the others, so two last boards ending at once still close it (task 39.144). A host who ends a running
simul draws the boards still being played (draw_simul_boards, owner decision of 13.12.2026, task 45.17 B-6).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta

from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.core.moments import as_utc
from src.core.types import JsonObject
from src.models.correspondence import CorrespondenceChallenge, CorrespondenceGame, CorrespondenceVacation, Simul
from src.models.game import Game, GameStatus
from src.models.game_outcome import GameResult, Termination
from src.models.game_outcome import validate as validate_outcome
from src.models.user import User
from src.services import account_state, contact_rules, kid_mode, notifications, openings, player_kinds
from src.services import correspondence_rules as rules
from src.services.pgn_export import build_pgn

logger = logging.getLogger(__name__)

# The Event and Site headers of the finished copy in games.
EVENT = "Correspondence game"
SITE = "Regence Correspondence"
SIMUL_EVENT = "Simultaneous exhibition"
SIMUL_SITE = "Regence Simul"
# How many finished games the list shows, newest first.
FINISHED_SHOWN = 20
# How many open challenges of other players the list shows, newest first.
OPEN_SHOWN = 30
# How many challenges to the player the list shows, newest first (task 45.17, B-15: the list was unbounded - any number
# of players could each leave one, and every row cost two queries).
INCOMING_SHOWN = 30
# Overdue games handled by one run of the scheduled task.
EXPIRE_BATCH = 200


def _now() -> datetime:
    return datetime.now(UTC)


class _Outbox:
    """
    Notifications recorded in the caller's transaction and sent to the open tabs only after the commit (the order of
    notifications.py: the network never holds a database session).
    """

    def __init__(self) -> None:
        self.items: list[tuple[int, JsonObject]] = []

    async def add(self, db: AsyncSession, user_id: int, kind: str, payload: JsonObject, *,
                  actor_id: int | None = None) -> None:
        """Records a notification; actor_id for a challenge (notifications.CONTACT_KINDS) - a closed one is dropped."""
        sent = await notifications.record(db, user_id, kind, payload, commit=False, actor_id=actor_id)
        if sent is not None:
            self.items.append((user_id, sent))

    async def send(self) -> None:
        for user_id, notification in self.items:
            await notifications.deliver(user_id, notification)


async def _each_game(db: AsyncSession, games: Sequence[CorrespondenceGame], outbox: _Outbox, label: str,
                     work: Callable[[CorrespondenceGame], Awaitable[bool]]) -> int:
    """
    Runs work(game) for every game of a scheduled batch in its own savepoint (task 45.17, B-11): a game that cannot be
    processed - a corrupt move line - is rolled back alone, its notifications are dropped from the outbox, and it is
    logged with its id; the rest of the batch goes on. Before, one such game rolled back the whole batch, and being the
    oldest it did so on every run, so no game expired any more. work returns whether it did something. Returns how many
    games it did something for.
    """
    done = 0
    for game in games:
        game_id, mark = game.id, len(outbox.items)
        try:
            async with db.begin_nested():
                acted = await work(game)
        except SoftTimeLimitExceeded:
            raise  # a Celery task's time is up (task 39.98): not this step's failure to carry on past
        except Exception:
            del outbox.items[mark:]
            logger.exception("correspondence %s skipped game %s; the batch goes on", label, game_id)
            continue
        done += int(acted)
    return done


# --- challenges -----------------------------------------------------------------------------------------------

async def _active_games(db: AsyncSession, user_id: int) -> int:
    return await db.scalar(select(func.count()).select_from(CorrespondenceGame).where(
        CorrespondenceGame.status == "active", CorrespondenceGame.simul_id.is_(None),
        or_(CorrespondenceGame.white_id == user_id, CorrespondenceGame.black_id == user_id))) or 0


async def _lock_players(db: AsyncSession, *user_ids: int) -> None:
    """
    Locks the players' rows until the transaction ends (PostgreSQL FOR NO KEY UPDATE), in id order so two callers never wait
    for each other crosswise (task 39.57); accept takes the same lock through account_state.lock_open_accounts, after
    the accounts' shared locks, and reads the accounts open. The limits below are "count, then write": without the lock
    two requests at once (a double click, two tabs, two acceptors of two challenges of one author) both read the old
    count and both write, past MAX_ACTIVE_GAMES, MAX_PENDING_CHALLENGES or the one waiting challenge per addressee.
    """
    # FOR NO KEY UPDATE (key_share): it still serialises these callers, but does not hold up inserts elsewhere that
    # only reference the players (notifications, games) by a foreign key.
    await db.execute(select(User.id).where(User.id.in_(sorted(set(user_ids)))).order_by(User.id)
                     .with_for_update(key_share=True))


async def _ensure_room(db: AsyncSession, user: User) -> None:
    """The player may start one more game: fewer than MAX_ACTIVE_GAMES in progress."""
    if await _active_games(db, user.id) >= rules.MAX_ACTIVE_GAMES:
        raise DomainError("correspondence_game_limit", max=rules.MAX_ACTIVE_GAMES)


async def _ensure_not_blocked(db: AsyncSession, actor_id: int, other_id: int) -> None:
    """A block either way closes challenges between the two (contact_rules.block_refusal: who blocked picks the code)."""
    refusal = await contact_rules.block_refusal(db, actor_id, other_id, "challenge_closed")
    if refusal is not None:
        raise DomainError(refusal)


async def _real_player(db: AsyncSession, username: str) -> User:
    user = await db.scalar(select(User).where(func.lower(User.username) == username.lower(),
                                              *player_kinds.real_players()))
    if user is None:
        raise DomainError("player_not_found")
    return user


async def create_challenge(db: AsyncSession, author: User, *, opponent: str | None, days: int, color: str) -> JsonObject:
    """A challenge to a player by name, or an open one (opponent None); the named player gets a notification."""
    if days not in rules.DAYS_PER_MOVE:
        raise DomainError("correspondence_days_invalid", days=days)
    await _lock_players(db, author.id)   # the checks below and the insert run one request of the author at a time
    await _ensure_room(db, author)
    pending = await db.scalar(select(func.count()).select_from(CorrespondenceChallenge)
                              .where(CorrespondenceChallenge.from_id == author.id)) or 0
    if pending >= rules.MAX_PENDING_CHALLENGES:
        raise DomainError("correspondence_challenge_limit", max=rules.MAX_PENDING_CHALLENGES)
    target = None
    if opponent is not None:
        target = await _real_player(db, opponent)
        if target.id == author.id:
            raise DomainError("self_play")
        if target.kid_mode and await kid_mode.hidden_kids(db, author.id, [target.id]):
            # A child who does not follow the author is unknown to them (task 44.5), not "closed": no existence oracle.
            raise DomainError("player_not_found")
        # One waiting challenge per addressee (task 45.17, B-15): the per-author cap alone let one player fill another's
        # list with the same invitation. Checked under the author's row lock, and the partial unique index
        # uq_correspondence_challenges_pair keeps it in the database too (task 39.57).
        if await db.scalar(select(CorrespondenceChallenge.id).where(
                CorrespondenceChallenge.from_id == author.id, CorrespondenceChallenge.to_id == target.id).limit(1)):
            raise DomainError("correspondence_challenge_pending")
        # A challenge addressed to one player is a personal invitation: blocks and kid mode (contact_rules.may_invite).
        refusal = await contact_rules.invite_refusal(db, author, target)
        if refusal is not None:
            raise DomainError(refusal)
    challenge = CorrespondenceChallenge(from_id=author.id, to_id=target.id if target else None, days_per_move=days,
                                        color=color)
    db.add(challenge)
    try:
        await db.flush()
    except IntegrityError:
        # uq_correspondence_challenges_pair: unreachable while the author's row lock above holds, but if a path ever
        # bypasses it the player gets the same refusal instead of a 500.
        await db.rollback()
        raise DomainError("correspondence_challenge_pending") from None
    outbox = _Outbox()
    if target is not None:
        await outbox.add(db, target.id, "correspondence_challenge",
                         {"challenge_id": challenge.id, "from": author.username, "days": days}, actor_id=author.id)
    await db.commit()
    await outbox.send()
    return await _challenge_view(db, challenge)


async def _challenge_views(db: AsyncSession, challenges: Sequence[CorrespondenceChallenge]) -> list[JsonObject]:
    """The challenges for the page; the names of all their players in one query (it used to be two per row)."""
    ids = {c.from_id for c in challenges} | {c.to_id for c in challenges if c.to_id}
    names = dict((await db.execute(select(User.id, User.username).where(User.id.in_(ids)))).tuples().all()) if ids else {}
    return [{"id": c.id, "from": names.get(c.from_id), "to": names.get(c.to_id) if c.to_id else None,
             "days": c.days_per_move, "color": c.color,
             "created_at": c.created_at.isoformat() if c.created_at else None} for c in challenges]


async def _challenge_view(db: AsyncSession, challenge: CorrespondenceChallenge) -> JsonObject:
    return (await _challenge_views(db, [challenge]))[0]


async def _locked_challenge(db: AsyncSession, challenge_id: int) -> CorrespondenceChallenge | None:
    """
    The challenge with its row locked until the transaction ends (PostgreSQL FOR UPDATE; task 45.4), read fresh from the
    database: the one place where accept and withdraw take a challenge, so only one of them can consume it.
    """
    challenge: CorrespondenceChallenge | None = (await db.execute(
        select(CorrespondenceChallenge).where(CorrespondenceChallenge.id == challenge_id).with_for_update(),
        execution_options={"populate_existing": True})).scalar_one_or_none()
    return challenge


async def accept(db: AsyncSession, user: User, challenge_id: int) -> JsonObject:
    """
    Accept a challenge addressed to the player or an open one of someone else: the game starts, the author is told. The
    challenge row is locked first (_locked_challenge, task 45.4): two acceptors of an open challenge, or a double click,
    used to both read it and both start a game; now the second waits for the first to commit and finds it gone. A
    challenge by name is checked again as the personal invitation it is (task 39.164): either player may have turned kid
    mode on, or a child stopped following the other, while it waited.
    """
    challenge = await _locked_challenge(db, challenge_id)
    if challenge is None or (challenge.to_id is not None and challenge.to_id != user.id):
        raise DomainError("challenge_gone")
    if challenge.from_id == user.id:
        raise DomainError("own_challenge")
    author = await db.get(User, challenge.from_id)
    if author is None or author.is_bot or account_state.is_closed(author):
        raise DomainError("challenge_gone")
    if challenge.to_id is not None:
        refusal = await contact_rules.invite_refusal(db, user, author)
        if refusal is not None:
            raise DomainError(refusal)
    else:
        await _ensure_not_blocked(db, user.id, author.id)
    # Both players' game counts are checked under their row locks: two challenges of one author accepted at once used to
    # both pass the author's limit (the challenge lock above covers one challenge only). Both accounts are read open
    # again under their account locks, taken after the rows (task 39.218): a closing of either that committed since the
    # check above is seen here, and one still running waits for this game's commit and then refuses with
    # account_in_correspondence.
    if len(await account_state.lock_open_accounts(db, (author.id, user.id), exclusive=True)) < 2:
        raise DomainError("challenge_gone")
    await _ensure_room(db, user)
    await _ensure_room(db, author)
    white_id, black_id = rules.colors(challenge.color, author.id, user.id)
    now = _now()
    first_deadline = rules.deadline_after(now, challenge.days_per_move, await vacation_until(db, white_id, now))
    game = CorrespondenceGame(white_id=white_id, black_id=black_id, days_per_move=challenge.days_per_move,
                              fen=rules.board_of("").fen(), status="active", turn_deadline=first_deadline)
    db.add(game)
    await db.delete(challenge)
    await db.flush()
    outbox = _Outbox()
    await outbox.add(db, author.id, "correspondence_accepted", {"game_id": game.id, "opponent": user.username})
    await db.commit()
    await outbox.send()
    return await view(db, game, user)


async def withdraw(db: AsyncSession, user: User, challenge_id: int) -> None:
    """
    The author cancels a challenge or the addressee declines it. The row is locked like in accept: a withdrawal racing an
    acceptance either wins (no game) or finds the challenge gone - never "withdrawn" while the game has started.
    """
    challenge = await _locked_challenge(db, challenge_id)
    if challenge is None or user.id not in (challenge.from_id, challenge.to_id):
        raise DomainError("challenge_gone")
    await db.delete(challenge)
    await db.commit()


# --- the lists and one game -------------------------------------------------------------------------------------

async def active_positions(db: AsyncSession, user_id: int) -> list[str]:
    """
    The current positions (FEN) of every correspondence game and simul board the player is playing now - what the engine
    routes refuse to look at (task 48.37). One indexed read; an empty list for a player with no such game.
    """
    rows = await db.scalars(
        select(CorrespondenceGame.fen).where(
            CorrespondenceGame.status == "active",
            or_(CorrespondenceGame.white_id == user_id, CorrespondenceGame.black_id == user_id),
        )
    )
    return list(rows)


async def overview(db: AsyncSession, user: User) -> JsonObject:
    """
    The player's correspondence page: games in progress (own move first, then by the nearest deadline), recently
    finished games, challenges to the player, the player's own challenges and open challenges of others.
    """
    # Simul boards are listed on the simul page, not here.
    mine = and_(or_(CorrespondenceGame.white_id == user.id, CorrespondenceGame.black_id == user.id),
                CorrespondenceGame.simul_id.is_(None))
    active = (await db.execute(select(CorrespondenceGame).where(mine, CorrespondenceGame.status == "active")
                               .order_by(CorrespondenceGame.turn_deadline))).scalars().all()
    finished = (await db.execute(select(CorrespondenceGame).where(mine, CorrespondenceGame.status == "finished")
                                 .order_by(CorrespondenceGame.finished_at.desc()).limit(FINISHED_SHOWN))).scalars().all()
    active_views = [await view(db, game, user) for game in active]
    active_views.sort(key=lambda g: not g["my_turn"])  # stable: own moves first, each part by deadline
    incoming = (await db.execute(select(CorrespondenceChallenge).where(CorrespondenceChallenge.to_id == user.id)
                                 .order_by(CorrespondenceChallenge.id.desc()).limit(INCOMING_SHOWN))).scalars().all()
    outgoing = (await db.execute(select(CorrespondenceChallenge).where(CorrespondenceChallenge.from_id == user.id)
                                 .order_by(CorrespondenceChallenge.id.desc()))).scalars().all()
    open_rows = (await db.execute(select(CorrespondenceChallenge).where(
        CorrespondenceChallenge.to_id.is_(None), CorrespondenceChallenge.from_id != user.id)
        .order_by(CorrespondenceChallenge.id.desc()).limit(OPEN_SHOWN))).scalars().all()
    return {
        "active": active_views,
        "finished": [await view(db, game, user) for game in finished],
        "incoming": await _challenge_views(db, incoming),
        "outgoing": await _challenge_views(db, outgoing),
        "open": await _challenge_views(db, open_rows),
        "days_options": list(rules.DAYS_PER_MOVE),
        "vacation": await vacation_status(db, user),
    }


async def view(db: AsyncSession, game: CorrespondenceGame, viewer: User | None) -> JsonObject:
    """A game for the client: players, moves, position, whose move and until when, a draw offer, the result."""
    white = await db.get(User, game.white_id)
    black = await db.get(User, game.black_id)
    board = rules.board_of(game.moves)
    turn = rules.side_to_move(board)
    my_color = None
    if viewer is not None:
        my_color = "white" if viewer.id == game.white_id else "black" if viewer.id == game.black_id else None
    return {
        "id": game.id,
        "white": {"id": game.white_id, "username": white.username if white else None},
        "black": {"id": game.black_id, "username": black.username if black else None},
        "moves": game.moves.split(), "fen": game.fen, "turn": turn, "my_color": my_color,
        "my_turn": game.status == "active" and my_color == turn,
        "days_per_move": game.days_per_move, "status": game.status,
        "turn_deadline": as_utc(game.turn_deadline).isoformat() if game.turn_deadline else None,
        "draw_offer": game.draw_offer, "result": game.result, "termination": game.termination,
        "game_id": game.game_id, "simul_id": game.simul_id,
    }


async def _game(db: AsyncSession, game_id: int, *, lock: bool = False) -> CorrespondenceGame:
    query = select(CorrespondenceGame).where(CorrespondenceGame.id == game_id)
    if lock:
        query = query.with_for_update()  # one move at a time per game (PostgreSQL row lock)
    game = await db.scalar(query)
    if game is None:
        raise DomainError("game_not_found", game_id=game_id)
    return game


async def get(db: AsyncSession, game_id: int, viewer: User) -> JsonObject:
    """One game; anyone signed in may look at it (correspondence games are public, like the live ones)."""
    return await view(db, await _game(db, game_id), viewer)


def _color_of(game: CorrespondenceGame, user: User) -> str:
    if user.id == game.white_id:
        return "white"
    if user.id == game.black_id:
        return "black"
    raise DomainError("not_a_player")


def _opponent_id(game: CorrespondenceGame, color: str) -> int:
    return game.black_id if color == "white" else game.white_id


async def _active_for(db: AsyncSession, game_id: int, user: User) -> tuple[CorrespondenceGame, str]:
    """
    The locked game of a player's action. A game whose deadline has passed is ended on time here first and the action
    is refused (game_not_in_progress): a move, a resignation or a draw after the deadline must not change a result
    the clock has already decided, even before the deadline task has run (task 39.3).
    """
    game = await _game(db, game_id, lock=True)
    color = _color_of(game, user)
    if game.status != "active" or await _settle_if_overdue(db, game, _now()):
        raise DomainError("game_not_in_progress")
    return game, color


async def _settle_if_overdue(db: AsyncSession, game: CorrespondenceGame, now: datetime) -> bool:
    """Ends a locked active game on time if its deadline has passed (commits and notifies); True - it ended."""
    if not rules.overdue(as_utc(game.turn_deadline) if game.turn_deadline else None, now):
        return False
    outbox = _Outbox()
    await _finish(db, game, *rules.timeout(rules.board_of(game.moves)), outbox)
    await db.commit()
    await outbox.send()
    return True


# --- moves and the end of the game ------------------------------------------------------------------------------

async def move(db: AsyncSession, user: User, game_id: int, uci: str, ply: int) -> JsonObject:
    """
    The player's move. ply is the number of moves the player saw: a move sent from an outdated page (the opponent
    has moved since, or the same move is sent twice) is the refusal move_out_of_sync. A move declines the opponent's
    draw offer.
    """
    game, color = await _active_for(db, game_id, user)
    stored = game.moves.split()
    if ply != len(stored):
        raise DomainError("move_out_of_sync")
    if rules.side_to_move(rules.board_of(game.moves)) != color:
        raise DomainError("not_your_turn")
    board, line, outcome = rules.play(game.moves, uci)
    now = _now()
    game.moves, game.fen, game.last_move_at = line, board.fen(), now
    if game.draw_offer and game.draw_offer != color:
        game.draw_offer = None
    outbox = _Outbox()
    if outcome is not None:
        await _finish(db, game, *outcome, outbox)
    else:
        opponent_id = _opponent_id(game, color)
        game.turn_deadline = (rules.deadline_after(now, game.days_per_move, await vacation_until(db, opponent_id, now))
                              if game.days_per_move else None)
        await outbox.add(db, opponent_id, "correspondence_move",
                         {"game_id": game.id, "opponent": user.username})
    await db.commit()
    await outbox.send()
    return await view(db, game, user)


async def resign(db: AsyncSession, user: User, game_id: int) -> JsonObject:
    game, color = await _active_for(db, game_id, user)
    outbox = _Outbox()
    await _finish(db, game, rules.resignation(color), Termination.RESIGNATION, outbox)
    await db.commit()
    await outbox.send()
    return await view(db, game, user)


async def offer_draw(db: AsyncSession, user: User, game_id: int) -> JsonObject:
    """Offer a draw, or accept the opponent's pending offer (the game ends by agreement)."""
    game, color = await _active_for(db, game_id, user)
    outbox = _Outbox()
    if game.draw_offer and game.draw_offer != color:
        await _finish(db, game, GameResult.DRAW, Termination.DRAW_AGREEMENT, outbox)
    elif game.draw_offer is None:
        game.draw_offer = color
        await outbox.add(db, _opponent_id(game, color), "correspondence_draw",
                         {"game_id": game.id, "opponent": user.username})
    await db.commit()
    await outbox.send()
    return await view(db, game, user)


async def decline_draw(db: AsyncSession, user: User, game_id: int) -> JsonObject:
    game, color = await _active_for(db, game_id, user)
    if not game.draw_offer or game.draw_offer == color:
        raise DomainError("no_draw_offer")
    game.draw_offer = None
    await db.commit()
    return await view(db, game, user)


async def _finish(db: AsyncSession, game: CorrespondenceGame, result: str, termination: str, outbox: _Outbox) -> None:
    """
    The end (without commit): the result, and a finished unrated copy in games for the archives and the review.
    Both players get a notification.
    """
    now = _now()
    reason = validate_outcome(result, termination)  # task 35.3: only a pair the registry allows is written
    game.status, game.result, game.termination = "finished", result, reason.value
    game.turn_deadline, game.draw_offer, game.finished_at = None, None, now
    white = await db.get(User, game.white_id)
    black = await db.get(User, game.black_id)
    moves = game.moves.split()
    simul = game.simul_id is not None
    site = SIMUL_SITE if simul else SITE
    pgn, final_fen = build_pgn(moves, white_name=white.username if white else "?",
                               black_name=black.username if black else "?", result=result,
                               event=SIMUL_EVENT if simul else EVENT, site=site, termination=reason.value)
    winner = game.white_id if result == GameResult.WHITE_WINS else game.black_id if result == GameResult.BLACK_WINS else None
    days_ms = (game.days_per_move or 0) * 86_400_000
    archived = Game(
        white_player_id=game.white_id, black_player_id=game.black_id, pgn=pgn, board_fen=final_fen, result=result,
        termination=reason.value, winner_id=winner, is_rated=False, base_time_ms=days_ms, increment_ms=0,
        status=GameStatus.COMPLETED, finished_at=now, pgn_date=now.strftime("%Y.%m.%d"), site=site,
        eco=openings.eco_code(moves),
    )
    db.add(archived)
    await db.flush()
    game.game_id = archived.id
    for player_id in (game.white_id, game.black_id):
        await outbox.add(db, player_id, "correspondence_over",
                         {"game_id": game.id, "result": result, "termination": termination})
    if game.simul_id is not None:
        await _close_simul_if_done(db, game.simul_id, game.id, now)


async def draw_simul_boards(db: AsyncSession, simul_id: int) -> tuple[int, _Outbox]:
    """
    The host ends a running simul (owner decision of 13.12.2026, task 45.17 B-6): every board of it still being played
    ends in a draw by adjudication - unrated and archived like any finished board, both players told. Without commit:
    the caller commits, then sends the returned outbox. The boards are locked in id order before the caller locks the
    simul - the order of a player's own move or resignation (board, then simul), so the two never wait on each other in
    a circle; a board a player has just ended is no longer active when its lock is granted and is left as it ended.
    Returns how many boards it drew and the outbox.
    """
    boards = (await db.execute(
        select(CorrespondenceGame).where(CorrespondenceGame.simul_id == simul_id, CorrespondenceGame.status == "active")
        .order_by(CorrespondenceGame.id).with_for_update(), execution_options={"populate_existing": True},
    )).scalars().all()
    outbox = _Outbox()
    for game in boards:
        await _finish(db, game, GameResult.DRAW, Termination.ADJUDICATION, outbox)
    return len(boards), outbox


async def _close_simul_if_done(db: AsyncSession, simul_id: int, finished_board: int, now: datetime) -> None:
    """
    A simul is finished when no other board of it is still being played. Its row is locked before the count (task
    39.144): the last two boards ending in parallel transactions each counted the other as still played, and the simul
    stayed running for good. The second closer now waits for the first to commit, and its count - a new statement under
    READ COMMITTED - sees that board ended. The lock comes after the board's, as in every path that ends a simul board (a
    move, a resignation, an accepted draw, the host's end in draw_simul_boards). It is FOR NO KEY UPDATE because the
    board's second write in this transaction makes PostgreSQL check its foreign key with a key-share lock on the simul's
    row, which FOR UPDATE would conflict with (two closers deadlocked). The flush makes the count see this board's own
    writes and keeps the locked re-read from dropping a pending change (task 39.150).
    """
    await db.flush()
    simul = (await db.execute(select(Simul).where(Simul.id == simul_id).with_for_update(key_share=True),
                              execution_options={"populate_existing": True})).scalar_one_or_none()
    playing = await db.scalar(select(func.count()).select_from(CorrespondenceGame).where(
        CorrespondenceGame.simul_id == simul_id, CorrespondenceGame.status == "active",
        CorrespondenceGame.id != finished_board)) or 0
    if simul is not None and playing == 0:
        simul.status, simul.finished_at = "finished", now


# --- vacation (task 35.19, owner decision 03.12.2026) --------------------------------------------------------------

async def _vacations(db: AsyncSession, user_id: int) -> list[CorrespondenceVacation]:
    return list((await db.execute(select(CorrespondenceVacation).where(CorrespondenceVacation.user_id == user_id)
                                  .order_by(CorrespondenceVacation.starts_at))).scalars().all())


def _ends(vacation: CorrespondenceVacation) -> datetime:
    return as_utc(vacation.starts_at) + timedelta(days=vacation.days)


async def vacation_until(db: AsyncSession, user_id: int, now: datetime) -> datetime | None:
    """The end of the player's vacation in progress, or None."""
    ends = [_ends(v) for v in await _vacations(db, user_id) if as_utc(v.starts_at) <= now < _ends(v)]
    return max(ends) if ends else None


async def vacation_status(db: AsyncSession, user: User, now: datetime | None = None) -> JsonObject:
    """For the correspondence page: the yearly allowance, the days left this year, the end of a vacation in progress."""
    moment = now or _now()
    vacations = await _vacations(db, user.id)
    used = sum(v.days for v in vacations if as_utc(v.starts_at).year == moment.year)
    until = await vacation_until(db, user.id, moment)
    return {"days_per_year": rules.VACATION_DAYS_PER_YEAR, "days_left": rules.vacation_days_left(used),
            "until": until.isoformat() if until else None}


async def start_vacation(db: AsyncSession, user: User, days: int, now: datetime | None = None) -> JsonObject:
    """
    Books a vacation of whole days from now. Every running deadline of the player (their move, ordinary games - simul
    boards have none) moves by its length, and a deadline that starts while it lasts starts at its end. A deadline that
    has already passed does not move: that game is ended on time now (task 39.3). One vacation at a time; it cannot be
    cut short (the days are spent when booked). Refusals: vacation_active, vacation_days_invalid.
    """
    # The player's row is locked first: two requests at once (a double click, two tabs) are checked one after the
    # other, so they cannot both pass the checks below and book more than the allowance. FOR NO KEY UPDATE (task
    # 39.125): it orders these bookings all the same, and a row elsewhere that merely refers to the player is not kept
    # waiting.
    await db.execute(select(User.id).where(User.id == user.id).with_for_update(key_share=True))
    # The moment is read only once the lock is held (#1829): read before it, the second of two requests could hold an
    # earlier moment than the first booking's.
    moment = now or _now()
    # One vacation at a time: any vacation not yet over blocks a new one - also one that starts after this moment (a
    # vacation starts when it is booked, so that is a booking stamped by a clock ahead of this one: another host, an NTP
    # step, an explicit now). "In progress" (vacation_until) would miss it and book a second (#1829, review).
    if any(_ends(vacation) > moment for vacation in await _vacations(db, user.id)):
        raise DomainError("vacation_active")
    left = (await vacation_status(db, user, moment))["days_left"]
    if not 1 <= days <= left:
        raise DomainError("vacation_days_invalid", left=left)
    db.add(CorrespondenceVacation(user_id=user.id, starts_at=moment, days=days))
    games = (await db.execute(select(CorrespondenceGame).where(
        CorrespondenceGame.status == "active", CorrespondenceGame.turn_deadline.is_not(None),
        or_(CorrespondenceGame.white_id == user.id, CorrespondenceGame.black_id == user.id),
    ).order_by(CorrespondenceGame.id).with_for_update())).scalars().all()  # fixed lock order: bookings cannot deadlock
    outbox = _Outbox()
    for game in games:
        if game.turn_deadline is None:
            continue
        deadline_at = as_utc(game.turn_deadline)
        if rules.overdue(deadline_at, moment):
            # Lost on time already (whoever is to move): the vacation must not revive it.
            await _finish(db, game, *rules.timeout(rules.board_of(game.moves)), outbox)
            continue
        mover_id = game.white_id if rules.side_to_move(rules.board_of(game.moves)) == "white" else game.black_id
        if mover_id == user.id:
            game.turn_deadline = deadline_at + timedelta(days=days)
    await db.commit()
    await outbox.send()
    return await vacation_status(db, user, moment)


async def remind_due(db: AsyncSession, now: datetime | None = None) -> int:
    """
    Scheduled (celery beat): the side to move gets one reminder per deadline once it is within its lead
    (rules.reminder_lead) - a correspondence_reminder notification, also as a push. Returns how many were sent.
    """
    moment = now or _now()
    candidates = (await db.execute(select(CorrespondenceGame).where(
        CorrespondenceGame.status == "active", CorrespondenceGame.days_per_move.is_not(None),
        CorrespondenceGame.turn_deadline > moment,
        CorrespondenceGame.turn_deadline <= moment + rules.REMINDER_LEAD_MAX,
        or_(CorrespondenceGame.reminded_deadline.is_(None),
            CorrespondenceGame.reminded_deadline != CorrespondenceGame.turn_deadline),
    ).order_by(CorrespondenceGame.turn_deadline).limit(EXPIRE_BATCH).with_for_update(skip_locked=True))).scalars().all()
    outbox = _Outbox()

    async def remind(game: CorrespondenceGame) -> bool:
        if game.turn_deadline is None or game.days_per_move is None:
            return False  # excluded by the query; the check narrows the types
        deadline_at = as_utc(game.turn_deadline)
        if not rules.reminder_due(deadline_at, game.days_per_move, moment):
            return False
        game.reminded_deadline = game.turn_deadline
        mover = rules.side_to_move(rules.board_of(game.moves))
        opponent = await db.get(User, _opponent_id(game, mover))
        await outbox.add(db, game.white_id if mover == "white" else game.black_id, "correspondence_reminder", {
            "game_id": game.id, "opponent": opponent.username if opponent else "?",
            "hours": rules.hours_left(deadline_at, moment)})
        return True

    await _each_game(db, candidates, outbox, "reminder", remind)
    await db.commit()
    await outbox.send()
    return len(outbox.items)


async def expire_overdue(db: AsyncSession, now: datetime | None = None) -> int:
    """
    Scheduled (celery beat): every game whose deadline has passed ends on time for the side to move. Returns how many
    games ended.
    """
    moment = now or _now()
    overdue = (await db.execute(select(CorrespondenceGame).where(
        CorrespondenceGame.status == "active", CorrespondenceGame.turn_deadline < moment)
        .order_by(CorrespondenceGame.turn_deadline).limit(EXPIRE_BATCH).with_for_update(skip_locked=True))).scalars().all()
    outbox = _Outbox()

    async def expire(game: CorrespondenceGame) -> bool:
        await _finish(db, game, *rules.timeout(rules.board_of(game.moves)), outbox)
        return True

    ended = await _each_game(db, overdue, outbox, "expiry", expire)
    await db.commit()
    await outbox.send()
    return ended
