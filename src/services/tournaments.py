# --- FILE: src/services/tournaments.py ---
"""
The course of a tournament (tasks 15.1, 15.4, A.1-A.3): creation with seeding and schedule, recording a game result and
advancing - the next games of a knockout match, the next round of a round robin or Swiss tournament, final places,
resignation from a tournament by the player. The rules themselves (schedule, tables, bracket) are in tournament_rules.py.

Data: the tables tournaments, tournament_players, tournament_games (src/models/tournament.py), the player's rating is
the User fields (src/services/rating.py), bot strength is calibration (bots/calibration.py), masters of the past -
bots/guests.py. The fair-play session of the player's game is opened and closed by ladder.py (the "tournament" scope, Redis).

Results are brought here by: the player's game (saving a game with a bot in src/api/bots.py, task 15.3, as well as
resignation and a repeated start here) and the simulation of bot-vs-bot games (tournament_simulation.py, Celery, task
15.2). The player cannot send a result themselves - there is no separate endpoint for that. The module is also called by
src/api/tournaments.py, tournament_career.py and time_machine.py.

A withdrawal writes its mark and every loss in one transaction (task 39.146), and the module reads the time only through
_now, which tests set (bug class 7). A start reads its game again once the fair-play session is open, and a forfeit
takes its game's session back only after the loss is committed, so a game closed in between never keeps a session
(task 39.153). Everything that closes games takes back only their session (take_back_sessions): a player has one
tournament session for all their tournaments (task 39.154).
"""

import json
import logging
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from redis.exceptions import RedisError
from sqlalchemy import exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.core.public_ids import numeric_id
from src.db.session import end_reads
from src.models.game_outcome import GameResult
from src.models.personality import BotPersonality
from src.models.tournament import Tournament, TournamentGame, TournamentPlayer
from src.models.user import User
from src.services import product_metrics, rating_ledger
from src.services import tournament_rules as rules
from src.services.bots.archetypes import ARCHETYPE_PREFIX, ARCHETYPES_BY_KEY
from src.services.bots.calibration import strength_of
from src.services.bots.guests import GUESTS_BY_ID
from src.services.rating import classify_time_control, elo_calculator, rated_game

logger = logging.getLogger(__name__)

# Tournament format: round robin, knockout, Swiss system.
Format = Literal["round_robin", "knockout", "swiss"]

# A bot game that a worker took and did not finish (crashed) can be taken again after CLAIM_TIMEOUT. Longer than the
# simulation task's hard time limit (src/worker/celery_app.py LONG_TASK_LIMITS, 30 min; task 43.9): with 15 minutes a
# slow but live game was claimed a second time while the first worker still played it - the engine work doubled.
CLAIM_TIMEOUT = timedelta(minutes=35)
# A bot game that was queued but not started is queued again no sooner than after REQUEUE_AFTER (task A.1):
# the tournament page polls the server every 3 s, and without this the Celery queue would grow with every poll.
REQUEUE_AFTER = timedelta(minutes=2)
# How many bot games of one owner's tournaments may wait in the shared simulation queue or be played at once (task 45.17
# B-8, owner decision of 13.12.2026). A player may run as many tournaments as they like, but the simulation worker plays
# one game at a time for everyone: without a share, twenty tournaments of one player put hundreds of games ahead of every
# other player's. With it the queue holds at most this many games per owner, a finished game hands its place to the
# owner's next one, and the owners take turns. Two keep the worker busy for a lone owner (one plays, one waits).
SIM_IN_FLIGHT_PER_OWNER = 2
# Allowed number of participants of an ordinary player tournament by format (for historical ones - rules.OPEN_*).
SIZES: dict[str, tuple[int, ...]] = {
    "round_robin": rules.ROUND_ROBIN_SIZES, "knockout": rules.KNOCKOUT_SIZES, "swiss": rules.SWISS_SIZES,
}


def _now() -> datetime:
    """The current moment (UTC): the one place this module reads the time, so a test can set it (bug class 7)."""
    return datetime.now(UTC)


@dataclass(frozen=True)
class ParticipantSpec:
    """
    An opponent in a tournament: a historical bot (id), an archetype (id), a player's personality (id in the database) or a
    master of the past from bots/guests.py (id) - it takes part as a personality with the key "guest:<id>" ("Time Machine",
    28.2).
    """

    kind: Literal["bot", "archetype", "personality", "guest"]
    id: str | int


@dataclass
class _Entrant:
    """A participant before seeding: who they are, strength at the start and listing order (order - for ties in seeding)."""
    kind: str
    rating: int
    user_id: int | None = None
    bot_key: str | None = None
    personality_name: str | None = None
    config_json: str | None = None
    order: int = 0


def _bot_ratings() -> dict[str, int]:
    """Stated ratings of the historical bots from the catalogue src/api/bots.py (id -> rating)."""
    from src.api.bots import AVAILABLE_BOTS

    return {str(b["id"]): int(str(b["rating"])) for b in AVAILABLE_BOTS}


async def _entrant(db: AsyncSession, owner: User, spec: ParticipantSpec, order: int) -> _Entrant:
    """
    Turns an entry into a participant with the strength at the start: for a bot and an archetype - by calibration, for a
    master of the past - the stated one, for a personality - target_elo from the config. Someone else's or an unknown
    personality - tournament_participant_unknown.
    """
    label = f"{spec.kind}:{spec.id}"
    if spec.kind == "bot":
        declared = _bot_ratings().get(str(spec.id))
        if declared is None:
            raise DomainError("tournament_participant_unknown", participant=label)
        return _Entrant("bot", strength_of(str(spec.id), declared).rating, bot_key=str(spec.id), order=order)
    if spec.kind == "archetype":
        archetype = ARCHETYPES_BY_KEY.get(f"{ARCHETYPE_PREFIX}{spec.id}")
        if archetype is None:
            raise DomainError("tournament_participant_unknown", participant=label)
        rating = strength_of(archetype.key, archetype.config.target_elo).rating
        return _Entrant("archetype", rating, bot_key=archetype.key, order=order)
    if spec.kind == "guest":
        guest = GUESTS_BY_ID.get(str(spec.id))
        if guest is None:
            raise DomainError("tournament_participant_unknown", participant=label)
        # A master of the past plays as a personality: the simulation and the player's game follow their character, and the key
        # lets the client show the name in the player's language.
        return _Entrant("personality", guest.rating, bot_key=guest.key, personality_name=guest.pgn_name,
                        config_json=guest.config.model_dump_json(), order=order)
    key = numeric_id(spec.id)  # not "²": int() of a Unicode digit raised (task 39.235)
    personality = await db.get(BotPersonality, key) if key is not None else None
    if personality is None or personality.owner_id != owner.id:
        raise DomainError("tournament_participant_unknown", participant=label)
    config = json.loads(personality.config_json)
    return _Entrant(
        "personality", int(config.get("target_elo", 1500)), personality_name=personality.name,
        config_json=personality.config_json, order=order,
    )


async def active_in_branch(db: AsyncSession, owner_id: int, stages: Collection[str]) -> Tournament | None:
    """
    The player's running tournament in the same progress branch (career stages); a resigned one (bots still
    finishing) does not interfere. Owner's decision (17.11): only its own branch blocks - own tournaments and the "Time
    Machine" run in parallel with anything, any number at once.
    """
    return (await db.execute(
        select(Tournament).where(
            Tournament.owner_id == owner_id, Tournament.status == "active", Tournament.withdrawn_at.is_(None),
            Tournament.career_stage.in_(list(stages)),
        ).limit(1)
    )).scalar_one_or_none()


async def create_tournament(
        db: AsyncSession,
        owner: User,
        fmt: Format,
        size: int,
        participants: list[ParticipantSpec],
        base_time_ms: int,
        increment_ms: int,
        career_stage: str | None = None,
        cycles: int = 1,
        open_size: bool = False,
        event_key: str | None = None,
        progress_branch: Collection[str] = (),
) -> Tournament:
    """
    Creates a tournament: checks the size and the field, seeds participants by strength at the start (the player first on a
    tie), writes the participants and the games of the first round (for a round robin - the schedule of all rounds at
    once). Commits itself. open_size - a tournament with a historical field ("Time Machine", 28.1): a round robin or a
    bracket for any number of participants within rules.OPEN_*; cycles - the number of circuits of a round robin. The
    player's own tournaments are created without them: sizes come from SIZES. progress_branch - career stages of the same
    branch: while one of them runs, a new one cannot start (checked under the owner's row lock). The field is size - 1
    opponents plus the player.
    """
    allowed: tuple[int, ...] | range = SIZES[fmt]
    if open_size and fmt == "round_robin":
        allowed = rules.OPEN_ROUND_ROBIN_SIZES
    elif open_size and fmt == "knockout":
        allowed = rules.OPEN_KNOCKOUT_SIZES
    if size not in allowed or not 1 <= cycles <= rules.MAX_CYCLES or (cycles > 1 and fmt != "round_robin"):
        raise DomainError("tournament_size_invalid", sizes=", ".join(map(str, SIZES[fmt])))
    if len(participants) != size - 1:
        raise DomainError("tournament_participants_count", expected=size - 1)
    keys = [f"{p.kind}:{p.id}" for p in participants]
    for key in keys:
        if keys.count(key) > 1:
            raise DomainError("tournament_participant_duplicate", participant=key)
    if progress_branch:
        # The owner's row is locked until the commit below (task 39.57): two tabs starting a stage of the same branch
        # both used to find none running and both create one. The second now waits and finds the first.
        await db.execute(select(User.id).where(User.id == owner.id).with_for_update(key_share=True))
        if await active_in_branch(db, owner.id, progress_branch) is not None:
            raise DomainError("tournament_active_exists")

    category = classify_time_control(base_time_ms, increment_ms)
    entrants = [_Entrant("user", owner.rating_for(category), user_id=owner.id, order=0)]
    entrants += [await _entrant(db, owner, spec, i + 1) for i, spec in enumerate(participants)]
    # Seeding: by rating at the start; on a tie - in listing order (the player first).
    entrants.sort(key=lambda e: (-e.rating, e.order))

    tournament = Tournament(
        owner_id=owner.id, format=fmt, size=size, status="active",
        base_time_ms=base_time_ms, increment_ms=increment_ms, current_round=1, career_stage=career_stage,
        event_key=event_key,
    )
    db.add(tournament)
    await db.flush()
    for seat, e in enumerate(entrants, 1):
        db.add(TournamentPlayer(
            tournament_id=tournament.id, seat=seat, kind=e.kind, user_id=e.user_id, bot_key=e.bot_key,
            personality_name=e.personality_name, config_json=e.config_json, rating=e.rating,
        ))

    if fmt == "round_robin":
        for rnd, pairs in enumerate(rules.round_robin_schedule(size, cycles), 1):
            for board, (white, black) in enumerate(pairs, 1):
                _add_game(db, tournament, rnd, board, rules.MatchGame("main", white, black, False))
    elif fmt == "swiss":
        for board, (white, black) in enumerate(rules.swiss_pairings(list(range(1, size + 1)), []), 1):
            _add_game(db, tournament, 1, board, rules.MatchGame("main", white, black, False))
    else:
        # The board number is the match's place in the bracket; those who passed the first round without playing have no game.
        for board, (high, low) in enumerate(rules.bracket_slots(size), 1):
            if low is not None:
                _add_game(db, tournament, 1, board, rules.match_game(high, low, "main"))
    await product_metrics.record_event(db, owner.id, product_metrics.TOURNAMENT_CREATED)
    await db.commit()
    await db.refresh(tournament)
    return tournament


def _add_game(db: AsyncSession, tournament: Tournament, rnd: int, board: int, game: rules.MatchGame) -> None:
    """Adds a game to the session; for a replay and a deciding game the time control is shortened (rules.shortened_control)."""
    base, inc = tournament.base_time_ms, tournament.increment_ms
    if game.shortened:
        base, inc = rules.shortened_control(base, inc)
    db.add(TournamentGame(
        tournament_id=tournament.id, round=rnd, board=board, stage=game.stage,
        white_seat=game.white, black_seat=game.black, base_time_ms=base, increment_ms=inc,
    ))


async def players_of(db: AsyncSession, tournament_id: int) -> list[TournamentPlayer]:
    """Participants of a tournament in seeding order (seat)."""
    return list((await db.execute(
        select(TournamentPlayer).where(TournamentPlayer.tournament_id == tournament_id).order_by(TournamentPlayer.seat)
    )).scalars().all())


async def games_of(db: AsyncSession, tournament_id: int, *, fresh: bool = False) -> list[TournamentGame]:
    """
    All games of a tournament by rounds and boards. fresh - the rows as the database has them now, overwriting games this
    session already holds (task 39.88): a count made under a lock must see what another worker committed meanwhile.
    The application's sessions do not autoflush: the caller flushes its own changes first, or the read overwrites them.
    """
    query = (select(TournamentGame).where(TournamentGame.tournament_id == tournament_id)
             .order_by(TournamentGame.round, TournamentGame.board, TournamentGame.id))
    if fresh:
        query = query.execution_options(populate_existing=True)
    return list((await db.execute(query)).scalars().all())


def _record(game: TournamentGame) -> rules.GameRecord:
    """A played game as a record for the pure rules (result is not None)."""
    return rules.GameRecord(game.white_seat, game.black_seat, game.result)  # type: ignore[arg-type]


async def record_result(
        db: AsyncSession, tournament: Tournament, game: TournamentGame, result: str, game_id: int | None = None,
) -> None:
    """
    Records a tournament game result and advances the tournament. Commits itself. The tournament and the game are re-read under
    row locks (SELECT ... FOR UPDATE): the result of a bot-game simulation (a Celery worker) and the player's game may
    arrive at the same time - the round then advances once, and a repeated record of the same game gets
    tournament_game_closed.
    """
    await _write_result(db, tournament, game, result, game_id)
    await db.commit()


async def _write_result(
        db: AsyncSession, tournament: Tournament, game: TournamentGame, result: str, game_id: int | None = None,
) -> None:
    """
    record_result without the commit, for a caller that writes more in the same transaction (withdraw). Ends with a
    flush, so the rows the advance added (a replay, the next round, places) are seen by the caller's next read - the
    sessions do not autoflush.
    """
    if result not in (GameResult.WHITE_WINS, GameResult.BLACK_WINS, GameResult.DRAW):
        raise ValueError(f"bad result {result}")
    await db.flush()  # the caller's unsaved changes must not be lost on re-read
    await db.refresh(tournament, with_for_update=True)
    await db.refresh(game, with_for_update=True)
    if game.tournament_id != tournament.id or tournament.status != "active" or game.result is not None:
        raise DomainError("tournament_game_closed")
    game.result = result
    game.game_id = game_id
    await db.flush()
    if tournament.format == "round_robin":
        await _advance_round_robin(db, tournament)
    elif tournament.format == "swiss":
        await _advance_swiss(db, tournament)
    else:
        await _advance_knockout(db, tournament)
    await db.flush()


async def _finish(tournament: Tournament) -> None:
    """Closes the tournament: status "finished" and the end time."""
    tournament.status = "finished"
    tournament.finished_at = _now()


async def _notify_round(db: AsyncSession, tournament: Tournament) -> None:
    """Notification centre (17.1): a round opened in which the player has a game. No socket delivery - the bell asks itself."""
    from src.services import notifications

    if tournament.withdrawn_at is not None:
        return
    mine = next((p.seat for p in await players_of(db, tournament.id) if p.kind == "user"), None)
    pending = [g for g in await games_of(db, tournament.id)
               if g.round == tournament.current_round and g.result is None and mine in (g.white_seat, g.black_seat)]
    if pending:
        await notifications.record(db, tournament.owner_id, "tournament_round",
                                   {"tournament_id": tournament.id, "round": tournament.current_round}, commit=False)


async def _advance_round_robin(db: AsyncSession, tournament: Tournament) -> None:
    """
    Round robin: while the current round has unplayed games - wait; the round is closed - the next one opens; everything
    played - final places by the table (rules.round_robin_standings).
    """
    games = await games_of(db, tournament.id)
    if any(g.result is None for g in games if g.round == tournament.current_round):
        return
    if any(g.result is None for g in games):
        # The round is closed - the next one opens (its bot-vs-bot games can be computed).
        tournament.current_round += 1
        await _notify_round(db, tournament)
        return
    players = await players_of(db, tournament.id)
    table = rules.round_robin_standings([p.seat for p in players], [_record(g) for g in games])
    place = {s.seat: s.place for s in table}
    for p in players:
        p.place = place[p.seat]
    await _finish(tournament)


async def _advance_swiss(db: AsyncSession, tournament: Tournament) -> None:
    """The round is closed - pairs of the next one by points (rules.swiss_pairings); the last round - final places."""
    games = await games_of(db, tournament.id)
    if any(g.result is None for g in games):
        return
    players = await players_of(db, tournament.id)
    seats = [p.seat for p in players]
    records = [_record(g) for g in games]
    if tournament.current_round >= rules.SWISS_ROUNDS[tournament.size]:
        place = {s.seat: s.place for s in rules.swiss_standings(seats, records)}
        for p in players:
            p.place = place[p.seat]
        await _finish(tournament)
        return
    tournament.current_round += 1
    # A player who resigned from the tournament (task A.3) does not play in new rounds: their game is recorded as a loss at
    # once.
    withdrawn = {p.seat for p in players if p.kind == "user"} if tournament.withdrawn_at is not None else set()
    for board, (white, black) in enumerate(rules.swiss_pairings(seats, records), 1):
        _add_game(db, tournament, tournament.current_round, board, rules.MatchGame("main", white, black, False))
    await db.flush()
    await _notify_round(db, tournament)
    if withdrawn:
        for game in await games_of(db, tournament.id):
            if game.round == tournament.current_round and {game.white_seat, game.black_seat} & withdrawn:
                game.result = loss_for("white" if game.white_seat in withdrawn else "black")
        await db.flush()
        await _advance_swiss(db, tournament)


async def _advance_knockout(db: AsyncSession, tournament: Tournament) -> None:
    """
    Knockout: a drawn match gets the next game (replay, then the deciding one); when all matches of a round are decided,
    the losers get the elimination round and the winners get the pairs of the next round; the final closes the tournament
    and assigns places.
    """
    games = [g for g in await games_of(db, tournament.id) if g.round == tournament.current_round]
    boards = sorted({g.board for g in games})
    won: dict[int, int] = {}
    pending = False
    for board in boards:
        match = [g for g in games if g.board == board]
        if any(g.result is None for g in match):
            pending = True
            continue
        main = next(g for g in match if g.stage == "main")
        high, low = sorted((main.white_seat, main.black_seat))
        state = rules.match_state(high, low, [(g.stage, _record(g)) for g in match])  # type: ignore[misc]
        if state.winner is None:
            assert state.next_game is not None
            _add_game(db, tournament, tournament.current_round, board, state.next_game)
            pending = True
        else:
            won[board] = state.winner
    if pending:
        return
    if tournament.current_round == 1:
        # Winners in bracket order; those who passed the first round without playing stand in their places.
        winners = [won[slot] if low is not None else high
                   for slot, (high, low) in enumerate(rules.bracket_slots(tournament.size), 1)]
    else:
        winners = [won[board] for board in boards]

    players = {p.seat: p for p in await players_of(db, tournament.id)}
    for board in boards:
        main = next(g for g in games if g.board == board and g.stage == "main")
        for seat in (main.white_seat, main.black_seat):
            if seat not in winners:
                players[seat].eliminated_round = tournament.current_round

    if len(winners) == 1:
        eliminated = {s: p.eliminated_round for s, p in players.items() if p.eliminated_round is not None}
        for seat, place in rules.knockout_places(tournament.size, eliminated, winners[0]).items():
            players[seat].place = place
        await _finish(tournament)
        return

    tournament.current_round += 1
    for board, (high, low) in enumerate(rules.knockout_next_round(winners), 1):
        _add_game(db, tournament, tournament.current_round, board, rules.match_game(high, low, "main"))
    await db.flush()
    await _notify_round(db, tournament)


@dataclass(frozen=True)
class PlayerGame:
    """The tournament game the player plays: tournament, game, their colour and opponent."""

    tournament: Tournament
    game: TournamentGame
    color: Literal["white", "black"]
    opponent: TournamentPlayer


async def player_game(db: AsyncSession, user: User, tournament_game_id: int) -> PlayerGame:
    """A game of the current round of the player's active tournament, still without a result; otherwise DomainError."""
    game = await db.get(TournamentGame, tournament_game_id)
    tournament = await db.get(Tournament, game.tournament_id) if game else None
    if game is None or tournament is None or tournament.owner_id != user.id:
        raise DomainError("tournament_not_found")
    if tournament.status != "active" or game.result is not None or game.round != tournament.current_round:
        raise DomainError("tournament_game_closed")
    seats = {p.seat: p for p in await players_of(db, tournament.id)}
    mine = next((p.seat for p in seats.values() if p.user_id == user.id), None)
    if mine not in (game.white_seat, game.black_seat):
        raise DomainError("tournament_game_mismatch")
    color: Literal["white", "black"] = "white" if game.white_seat == mine else "black"
    opponent = seats[game.black_seat if color == "white" else game.white_seat]
    return PlayerGame(tournament, game, color, opponent)


@dataclass(frozen=True)
class RatingChange:
    """Change of the player's rating for a tournament game: time-control category, rating before and after, the difference."""

    category: str
    before: int
    after: int
    delta: int


async def record_forfeit(db: AsyncSession, user_id: int, played: PlayerGame) -> None:
    """
    A started tournament game the player abandons (a confirmed restart, a withdrawal) is a rated loss: the rating, its
    ledger row and the result in one transaction (record_result commits). The forfeit has no game row, so the ledger row
    names the tournament game (cold audit 16.12.2026, item 5); nothing is rated for a player with the fair-play flag.
    The game is re-read under its lock before the rating moves, in the order of every rated save (the player, the
    tournament, the game): two tabs confirming the same restart, or a restart racing a withdrawal, find the result
    already written and get tournament_game_closed - not a second ledger row the unique index would refuse with a 500
    (review of 17.12).
    """
    await _write_forfeit(db, await locked_rated_user(db, user_id), played)
    await db.commit()


async def _write_forfeit(db: AsyncSession, rated: User, played: PlayerGame) -> None:
    """
    record_forfeit without the commit (withdraw); rated - the player's row already read under its lock. The caller's
    pending changes are flushed first: Session.refresh expires the object before it re-reads it and would drop them
    (withdraw's mark did), and the re-read guard of task 39.150 cannot see that form.
    """
    result = loss_for(played.color)
    await db.flush()
    await db.refresh(played.tournament, with_for_update=True)
    await db.refresh(played.game, with_for_update=True)
    if played.tournament.status != "active" or played.game.result is not None:
        raise DomainError("tournament_game_closed")
    change = apply_rating(rated, played, result)
    if change is not None:
        rating_ledger.record_forfeit(db, played.game.id, rated.id, change.category, change.before, change.delta)
    await _write_result(db, played.tournament, played.game, result)


async def locked_rated_user(db: AsyncSession, user_id: int) -> User:
    """
    The player's row read fresh under its lock before a rating change (task 43.14, P2-15): a tournament result, a forfeit
    or a withdrawal is a read-modify-write of the rating, and a PvP game finishing in the same category at the same moment
    (game_state locks the players' rows too) used to lose one of the two updates.
    """
    return (await db.execute(select(User).where(User.id == user_id).with_for_update(key_share=True)
                             .execution_options(populate_existing=True))).scalar_one()


def apply_rating(user: User, played: PlayerGame, result: str) -> RatingChange | None:
    """
    All tournaments are rated (owner's decision, 15.11): the player's game changes their rating in the tournament's
    time-control category. The opponent has the strength at the start of the tournament (TournamentPlayer.rating), their
    "rating" does not change. Without commit. None - the game is not rated: the player carries the fair-play flag, whose
    games go without rating against bots too (owner decision 15.12.2026, task 39.83; rating.rated_game, the lobby's rule).
    """
    if not rated_game(True, user):
        return None
    category = classify_time_control(played.tournament.base_time_ms, played.tournament.increment_ms)
    before = user.rating_for(category)
    games = user.games_played_for(category)
    opponent = played.opponent.rating
    if played.color == "white":
        after, delta, _, _ = elo_calculator.calculate_new_ratings(before, opponent, result, white_games=games)
    else:
        _, _, after, delta = elo_calculator.calculate_new_ratings(opponent, before, result, black_games=games)
    setattr(user, f"{category}_rating", after)
    setattr(user, f"{category}_games_played", games + 1)
    return RatingChange(category, before, after, delta)


def opponent_matches(opponent: TournamentPlayer, bot_id: str, personality_name: str | None) -> bool:
    """The game was played with the tournament opponent: a bot - by id, an archetype - by key, a personality - by name."""
    if opponent.kind == "bot":
        return bot_id == opponent.bot_key
    expected = opponent.bot_key if opponent.kind == "archetype" else opponent.personality_name
    return bot_id == "custom" and personality_name == expected


async def simulatable_games(db: AsyncSession, tournament: Tournament, *, fresh: bool = False) -> list[TournamentGame]:
    """
    Games of the current round without a result where both are bots: they are played by the server (task 15.2). None in a
    tournament the player left (task 45.17 B-8, owner decision of 13.12.2026): it is in no list, history or career, so
    playing its bot games out would only hold the shared simulation queue. fresh - see games_of.
    """
    if tournament.status != "active" or tournament.withdrawn_at is not None:
        return []
    humans = {p.seat for p in await players_of(db, tournament.id) if p.kind == "user"}
    return [
        g for g in await games_of(db, tournament.id, fresh=fresh)
        if g.round == tournament.current_round and g.result is None
        and g.white_seat not in humans and g.black_seat not in humans
    ]



def _aware(moment: datetime | None) -> datetime | None:
    """SQLite in tests returns a time without a zone - we treat it as UTC."""
    return moment.replace(tzinfo=UTC) if moment is not None and moment.tzinfo is None else moment


QueueMoments = tuple[datetime | None, datetime | None]


def queue_plan(moments: list[QueueMoments], now: datetime) -> list[int]:
    """
    Which of the owner's bot games go to the simulation queue now, by their (queued_at, started_at): indexes into
    moments, in-flight games due again first. The owner holds at most SIM_IN_FLIGHT_PER_OWNER games there (task 45.17
    B-8): a game queued and not yet finished keeps its place, and is due again if its task was lost (queued REQUEUE_AFTER
    ago and still not started, task A.1) or its worker crashed (started CLAIM_TIMEOUT ago); the free places go to the
    games never queued, in the order given (oldest tournament first).
    """
    in_flight = [i for i, (queued, started) in enumerate(moments) if queued is not None or started is not None]
    due = []
    for i in in_flight:
        queued, started = (_aware(moment) for moment in moments[i])
        if started is not None and started > now - CLAIM_TIMEOUT:
            continue                                   # being played
        if started is None and queued is not None and queued > now - REQUEUE_AFTER:
            continue                                   # waiting in the queue
        due.append(i)
    free = max(SIM_IN_FLIGHT_PER_OWNER - len(in_flight), 0)
    fresh = [i for i, (queued, started) in enumerate(moments) if queued is None and started is None][:free]
    return due + fresh


async def _owner_bot_game_moments(db: AsyncSession, owner_id: int) -> list[QueueMoments]:
    """
    (queued_at, started_at) of every game simulatable_games would give for the owner's tournaments, in one query of
    columns - no rows are loaded into the session, so a later locked read is not served stale objects.
    """
    human_seat = exists().where(
        TournamentPlayer.tournament_id == TournamentGame.tournament_id, TournamentPlayer.kind == "user",
        or_(TournamentPlayer.seat == TournamentGame.white_seat, TournamentPlayer.seat == TournamentGame.black_seat),
    )
    rows = (await db.execute(
        select(TournamentGame.queued_at, TournamentGame.started_at)
        .join(Tournament, Tournament.id == TournamentGame.tournament_id)
        .where(Tournament.owner_id == owner_id, Tournament.status == "active", Tournament.withdrawn_at.is_(None),
               TournamentGame.round == Tournament.current_round, TournamentGame.result.is_(None), ~human_seat)
    )).all()
    return [(queued, started) for queued, started in rows]


async def _lock_owner(db: AsyncSession, owner_id: int) -> None:
    """
    The owner's users row, locked until the commit: queue decisions for one owner are taken one after another. FOR NO KEY
    UPDATE (task 39.125) orders them all the same and does not keep a foreign key check on the owner waiting.
    """
    await db.execute(select(User.id).where(User.id == owner_id).with_for_update(key_share=True))


async def mark_for_queue(db: AsyncSession, tournament: Tournament) -> list[int]:
    """
    Bot games of the tournament owner's tournaments that are due in the shared simulation queue (queue_plan); marks them
    with queued_at, commits and returns their ids - the caller publishes them. Called with the tournament whose page was
    polled or whose game just ended, it may queue a game of another tournament of the same owner.
    The page polls every 3 s and nearly always finds nothing due (audit 39.85): that is answered from one column query,
    with no lock and no commit. Only when something is due is the owner's users row locked and the plan made again on
    fresh rows, so a page poll and a worker's finished game count one after another instead of both filling the same
    free place.
    """
    now = _now()
    owner_id = tournament.owner_id
    if not queue_plan(await _owner_bot_game_moments(db, owner_id), now):
        return []
    await _lock_owner(db, owner_id)
    # Fresh rows, not the session's identity map (task 39.88): a worker that recorded a result had loaded these games
    # already, and a game another worker queued since would still look waiting - the share would be exceeded. The
    # session's own changes are flushed first: the application's sessions do not autoflush, and the fresh read would
    # overwrite them.
    await db.flush()
    owned = (await db.execute(
        select(Tournament).where(Tournament.owner_id == owner_id, Tournament.status == "active",
                                 Tournament.withdrawn_at.is_(None)).order_by(Tournament.id)
        .execution_options(populate_existing=True)
    )).scalars().all()
    games = [game for owned_one in owned for game in await simulatable_games(db, owned_one, fresh=True)]
    ids = []
    for i in queue_plan([(game.queued_at, game.started_at) for game in games], now):
        games[i].queued_at = now
        ids.append(games[i].id)
    await db.commit()                                  # also ends the owner's row lock
    return ids


def opponent_session_key(opponent: TournamentPlayer) -> str:
    """Opponent key for a fair-play game session (src/services/ladder.py): this is how the client requests their moves."""
    if opponent.kind in ("bot", "archetype") and opponent.bot_key:
        return opponent.bot_key
    return "custom:other"


def loss_for(color: str) -> str:
    """The game result as a loss of side color ("white" or "black")."""
    return GameResult.BLACK_WINS if color == "white" else GameResult.WHITE_WINS


@dataclass(frozen=True)
class StartResult:
    """Outcome of a player starting a tournament game: the game, whether it had been started before, and whether that
    repeated start recorded a loss."""

    played: PlayerGame
    # The game was started before (by this or another tab or device): without the player's confirmation nothing changes.
    already_started: bool
    # The player confirmed restarting an abandoned game: it is a loss (task A.2).
    forfeited: bool


async def start_player_game(
        db: AsyncSession, user: User, tournament_game_id: int, forfeit: bool = False,
) -> StartResult:
    """
    The player starts their tournament game. The first start - taking the game and a fair-play session. A repeated start of
    an already started game changes nothing (already_started) unless the player confirms it (forfeit): then it is a loss,
    otherwise a game being lost could be abandoned and started anew (task A.2). Without the confirmation a second tab or a
    "Play" pressed while the game is still on the board never turns a game in progress into a loss (task 41.41: a player's
    mate was refused because such a start had already recorded the loss). A game closed between the claim and its
    session (a withdrawal from another tab, task 39.153) is refused (tournament_game_closed) and the session taken back.
    """
    from src.services import ladder

    played = await player_game(db, user, tournament_game_id)
    if played.game.started_at is not None:
        if not forfeit:
            return StartResult(played, already_started=True, forfeited=False)
        # An abandoned game is a rated loss (record_forfeit commits). Its session goes after that commit, as a
        # withdrawal's does (task 39.153): a start of the game on another device that opens its session meanwhile either
        # sees the loss when it reads the game again or has its session removed here. Only this game's session goes -
        # another game the player started since keeps its own.
        await record_forfeit(db, user.id, played)
        await take_back_sessions(user.id, {played.game.id})
        return StartResult(played, already_started=True, forfeited=True)
    # The start claims the game with one conditional UPDATE (task 45.17, B-7): two devices at once both found
    # started_at empty above, both started and played, and one result was lost. Only one UPDATE matches the row; the
    # other device gets "already started", exactly as a later "Play" would. The game must still have no result (task
    # 39.146): a start that waited on a withdrawal's lock of the game must not claim the game the withdrawal closed.
    claimed = await db.scalar(update(TournamentGame).where(
        TournamentGame.id == played.game.id, TournamentGame.started_at.is_(None), TournamentGame.result.is_(None))
        .values(started_at=_now()).returning(TournamentGame.id))
    await db.commit()
    if claimed is None:
        return StartResult(played, already_started=True, forfeited=False)
    try:
        await ladder.open_session(
            user.id, opponent_session_key(played.opponent), played.color, scope="tournament",
            tournament_game_id=played.game.id,
        )
    except RedisError:
        # No fair-play session, no started game (task 39.56): the claim is undone, so the next "Play" starts it afresh
        # with a session instead of answering already_started for a game nothing guards.
        logger.exception("tournament game %s: fair-play session not opened, the start is undone", played.game.id)
        # Only this claim is undone: a game another device forfeited meanwhile keeps its result (as abort_unstarted_game).
        await db.execute(update(TournamentGame).where(
            TournamentGame.id == played.game.id, TournamentGame.result.is_(None), TournamentGame.started_at.is_not(None))
            .values(started_at=None))
        await db.commit()
        raise
    # The game is read again once its session is open (task 39.153): a withdrawal or a forfeit from another device that
    # closed it after the claim, and removed the player's session before this one was written, would leave this session
    # behind for a closed game until its lifetime ends. Both remove the session only after their commit, so either that
    # removal comes after this open, or the commit came before this read and the read sees the result - then the start
    # takes its session back, with no transaction open during the Redis call.
    if await db.scalar(select(TournamentGame.result).where(TournamentGame.id == played.game.id)) is not None:
        await end_reads(db)
        await take_back_sessions(user.id, {played.game.id})
        raise DomainError("tournament_game_closed")
    return StartResult(played, already_started=False, forfeited=False)


async def take_back_sessions(user_id: int, tournament_game_ids: Collection[int]) -> None:
    """
    Removes the player's fair-play session after the games it may belong to were closed - by a save (src/api/bots.py), a
    forfeit, a withdrawal, or while a start was opening it (task 39.153) - and only while the session is one of these
    games': the player has one tournament session, and a game of another tournament started since keeps it (task
    39.154). A failure is logged: the session then ends with its lifetime (ladder.LADDER_SESSION_TTL_S), and the
    caller's answer stands - its result is committed already.
    """
    from src.services import ladder

    try:
        await ladder.clear_game_session(user_id, tournament_game_ids)
    except (RedisError, ladder.FairSessionBusyError):
        logger.exception("tournament games %s: the fair-play session of user %s not taken back after they closed",
                         sorted(tournament_game_ids), user_id)


async def abort_unstarted_game(db: AsyncSession, user: User, tournament_game_id: int) -> None:
    """
    The player cancels their tournament game before making a move (owner decision of 08.12.2026, task 44.7): the
    fair-play session goes (ladder.abort_unstarted, abort_too_late once the player has moved) and the game becomes
    unstarted again - no result, no rating, it can be started later like a fresh one.

    Nothing cancelled is refused with a code, never answered as a cancel (task 39.156: the board shows any success as a
    cancelled game). With no session of this game - the check and the removal are one WATCH, so a session another start
    wrote meanwhile stays - a game that is closed or not the player's is refused as player_game refuses it, a game never
    started with tournament_game_not_started, and a started one whose session is gone (another game of the player
    started since, or it outlived its lifetime) with tournament_game_abort_unavailable. A session left for a game that
    has its result already (it outlived a failed take-back) goes, and the cancel is refused with tournament_game_closed.
    The caller's checks read the database: that read ends before the Redis round trips (task 39.160).
    """
    from src.services import ladder

    await end_reads(db)
    if await ladder.abort_unstarted(user.id, "tournament", tournament_game_id=tournament_game_id) is None:
        played = await player_game(db, user, tournament_game_id)
        if played.game.started_at is None:
            raise DomainError("tournament_game_not_started")
        raise DomainError("tournament_game_abort_unavailable")
    reopened = await db.execute(update(TournamentGame).where(TournamentGame.id == tournament_game_id,
                                                             TournamentGame.result.is_(None)).values(started_at=None))
    await db.commit()
    if reopened.rowcount != 1:  # type: ignore[attr-defined]
        raise DomainError("tournament_game_closed")


async def withdraw(db: AsyncSession, user: User, tournament: Tournament) -> None:
    """
    The player resigns from the tournament: their unplayed games are losses (task A.3), a started one a rated loss. The
    bot games left are not played any more (task 45.17 B-8, owner decision of 13.12.2026; simulatable_games): the
    tournament stays as it was left.

    One transaction (task 39.146, cold audit 23.12): the mark and every loss commit together or not at all. The mark was
    committed first, so a withdrawal cut midway (a game closed by a parallel save, a dropped request) left games without
    a result - a started one without its rated loss - and a repeat was refused. The player's row is locked first, in
    the order of every rated save (the player, the tournament, the game), so a save or a confirmed restart of the same
    game waits for the withdrawal and then finds the game closed. Each game is decided under its own lock: a start that
    landed after the games were read (one conditional UPDATE, start_player_game) makes it a rated loss. The fair-play
    session of the games it closed is taken back after the commit (take_back_sessions; a postponed game of another
    tournament keeps its own, task 39.154); a Redis failure there is logged, not answered as an error - the withdrawal
    is done, and the session ends with its TTL.
    """
    # Locked even when no game of the player was started: the order (the player, the tournament, the game) must be the
    # same on every path, or a rated save holding the player's row and this withdrawal holding the tournament deadlock.
    rated = await locked_rated_user(db, user.id)
    await db.refresh(tournament, with_for_update=True)
    if tournament.status != "active" or tournament.withdrawn_at is not None:
        raise DomainError("tournament_game_closed")
    seats = {p.seat: p for p in await players_of(db, tournament.id)}
    mine = next((seat for seat, p in seats.items() if p.user_id == user.id), None)
    tournament.withdrawn_at = _now()
    # Each pass writes a result to one of the player's games (the advance itself loses their games of new rounds), so
    # the loop ends when none is left or the tournament has finished: a tournament has finitely many games, and a game
    # coming up a second time - its loss did not stick - stops it instead of spinning with every lock held.
    written: set[int] = set()
    while tournament.status == "active":
        game = next((g for g in await games_of(db, tournament.id, fresh=True)
                     if g.result is None and mine in (g.white_seat, g.black_seat)), None)
        if game is None:
            break
        if game.id in written:
            raise RuntimeError(f"withdraw: tournament game {game.id} is still open after its loss was written")
        written.add(game.id)
        await db.refresh(game, with_for_update=True)
        color: Literal["white", "black"] = "white" if game.white_seat == mine else "black"
        if game.started_at is not None:
            # Resigning in the middle of a started game is a rated loss; unplayed games do not change the rating.
            opponent = seats[game.black_seat if color == "white" else game.white_seat]
            await _write_forfeit(db, rated, PlayerGame(tournament, game, color, opponent))
        else:
            await _write_result(db, tournament, game, loss_for(color))
    await db.commit()
    if written:
        await take_back_sessions(user.id, written)
