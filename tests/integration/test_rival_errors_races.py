"""
Task 39.178 on a real PostgreSQL: the mistakes a player made after a historical bot's book move are counted once a game,
whatever order the reviews finish in and however many workers review at once (src/services/bots/memory.py,
record_rival_errors). Two reviews of one game at once count it once: the second claim of bot_rival_error_games waits for
the first transaction and then does nothing, or counts once if the first rolled back - shown step by step with the wait
read from pg_stat_activity, and with two plain parallel calls. Two reviews of two games at once lose neither count: the
increments are atomic, where `row.errors += 1` let one overwrite the other.
"""

import asyncio
import json
import os

import chess
import pytest
from sqlalchemy import insert, select, text

from src.api import bots
from src.models.bot_memory import BotRival, BotRivalErrorGame, BotRivalStat
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services.bots import BOT_INSTANCES, memory
from src.services.bots.base import normalize_fen_key

# How often and how long the test looks for the second review's lock wait: at most 10 s, far above the milliseconds it
# takes, so a slow runner still sees it.
WAIT_POLLS = 200
WAIT_POLL_S = 0.05
# Sessions of this database waiting for a lock (the second review's claim queued behind the first transaction's row).
LOCK_WAITERS = text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


def _line() -> tuple[list[str], str]:
    """1.e4, Morphy's first reply from his book and a move outside it; the key of the position before that reply."""
    board = chess.Board()
    board.push_uci("e2e4")
    key = normalize_fen_key(board)
    reply = str(BOT_INSTANCES["morphy"].opening_book[key][0][0])
    return ["e2e4", reply, "a2a3"], key


def _review(moves: list[str]) -> str:
    """A ready review where White, the player, blundered on ply 3, right after the bot's book reply."""
    return json.dumps({"moves": [{"ply": i + 1, "uci": uci, "color": "white" if i % 2 == 0 else "black",
                                  "classification": "Blunder" if i == 2 else "Best"} for i, uci in enumerate(moves)]})


async def _setup(pg, games: int) -> tuple[list[int], int, str, str]:
    """A player, Morphy's user, their rival summary and the stat of the book reply; finished reviewed games between them."""
    moves, key = _line()
    async with pg() as db:
        player = User(username="rival_player", hashed_password="pw")
        db.add(player)
        bot = await bots._get_or_create_bot_user(db, "morphy")
        await db.flush()
        db.add(BotRival(bot_id="morphy", user_id=player.id, games=games))
        db.add(BotRivalStat(bot_id="morphy", user_id=player.id, fen_key=key, uci=moves[1], games=games))
        rows = [Game(white_player_id=player.id, black_player_id=bot.id, status=GameStatus.COMPLETED, base_time_ms=180000,
                     increment_ms=0, is_rated=False, result="0-1", pgn="1. e4 *", analysis_json=_review(moves))
                for _ in range(games)]
        db.add_all(rows)
        await db.commit()
        return [row.id for row in rows], player.id, key, moves[1]


async def _errors(pg, player_id: int, key: str, uci: str) -> int:
    async with pg() as db:
        return await db.scalar(select(BotRivalStat.errors).where(
            BotRivalStat.user_id == player_id, BotRivalStat.fen_key == key, BotRivalStat.uci == uci))


async def _record(pg, game_id: int) -> int:
    async with pg() as db:
        return await memory.record_rival_errors(db, game_id)


async def test_two_reviews_of_one_game_at_once_count_it_once(pg):
    (game_id,), player_id, key, uci = await _setup(pg, 1)
    counted = await asyncio.gather(_record(pg, game_id), _record(pg, game_id))
    assert sorted(counted) == [0, 1]
    assert await _errors(pg, player_id, key, uci) == 1
    async with pg() as db:
        assert await db.scalar(select(BotRivalErrorGame.game_id)) == game_id


async def _second_review_behind_a_held_claim(pg, game_id: int, end) -> int:
    """
    A review of `game_id` started while another transaction holds the game's claim uncommitted: it is seen waiting for
    the lock, then `end` (commit or rollback) finishes the holder; the review's count is returned.
    """
    async with pg() as holder:
        await holder.execute(insert(BotRivalErrorGame).values(game_id=game_id))
        second = asyncio.create_task(_record(pg, game_id))
        waiting = 0
        async with pg() as probe:
            for _ in range(WAIT_POLLS):
                waiting = await probe.scalar(LOCK_WAITERS)
                if waiting or second.done():
                    break
                await asyncio.sleep(WAIT_POLL_S)
        assert waiting == 1 and not second.done()      # the second claim waits for the first transaction
        await end(holder)
    return await second


async def test_a_second_claim_waits_for_the_first_and_counts_nothing_once_it_commits(pg):
    (game_id,), player_id, key, uci = await _setup(pg, 1)
    assert await _second_review_behind_a_held_claim(pg, game_id, lambda db: db.commit()) == 0
    assert await _errors(pg, player_id, key, uci) == 0       # the holder only claimed; the second counted nothing


async def test_a_rolled_back_claim_frees_the_game_for_the_waiting_review(pg):
    # A review that fails after its claim (the worker dies, the database errs) rolls the claim back with it, so the
    # retry - here the review already waiting - counts the game once.
    (game_id,), player_id, key, uci = await _setup(pg, 1)
    assert await _second_review_behind_a_held_claim(pg, game_id, lambda db: db.rollback()) == 1
    assert await _errors(pg, player_id, key, uci) == 1


async def test_two_reviews_of_two_games_at_once_lose_neither_count(pg):
    game_ids, player_id, key, uci = await _setup(pg, 2)
    assert await asyncio.gather(*(_record(pg, game_id) for game_id in game_ids)) == [1, 1]
    assert await _errors(pg, player_id, key, uci) == 2


async def test_reviews_finishing_out_of_order_count_every_game(pg):
    game_ids, player_id, key, uci = await _setup(pg, 3)
    for game_id in reversed(game_ids):          # the latest game's review first, the earliest last (retried, say)
        assert await _record(pg, game_id) == 1
    assert await _errors(pg, player_id, key, uci) == 3
    async with pg() as db:
        assert (await db.scalar(select(BotRival.errors_game_id))) is None    # the old mark no longer moves
