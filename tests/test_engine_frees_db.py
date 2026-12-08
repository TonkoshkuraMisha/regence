"""
No pool connection is held while the engine works (task 45.11, finding D-2 of the second cold pass of 08.12.2026): the
bot move routes and the full game review read what they need, end the read transaction (db.session.end_reads) and only
then wait for an engine slot and think. Before, a read opened after the fair-play guard stayed open through the engine
call, and about thirty concurrent bot moves or reviews exhausted the database pool, so sign-in waited up to 30 s.
Each test records the order of "end_reads" and "engine".
"""

import pytest

from src.db import session as db_session
from src.models.game import Game, GameStatus
from src.services import analysis_service
from src.services.bots import BOT_INSTANCES

BOT_ID = "morphy"
MIDDLEGAME = "r1bq1rk1/pp2bppp/2n1pn2/3p4/2PP4/2N1PN2/PP3PPP/R2QKB1R w KQ - 0 9"


@pytest.fixture
def order(monkeypatch):
    seen: list[str] = []
    real = db_session.end_reads

    async def spy(db):
        seen.append("end_reads")
        await real(db)

    monkeypatch.setattr(db_session, "end_reads", spy)
    monkeypatch.setattr(analysis_service, "end_reads", spy)
    return seen


def test_a_bot_move_frees_the_db_connection_before_the_engine(client, order, monkeypatch):
    bot = BOT_INSTANCES[BOT_ID]

    def engine_move(fen, seen_positions=None):
        order.append("engine")
        return {"uci": "e1e2", "san": "Ke2", "fen_after": fen, "source": "engine", "comment": None}

    monkeypatch.setattr(bot, "choose_move", engine_move)
    client.post("/api/v1/bots/move", json={"bot_id": BOT_ID, "fen": MIDDLEGAME})
    assert order[-2:] == ["end_reads", "engine"]


async def test_a_full_review_frees_the_db_connection_before_the_engine(db_session, test_user_1, test_user_2, order,
                                                                       monkeypatch):
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED,
                result="1-0", pgn='[Result "1-0"]\n\n1. f3 e5 2. g4 Qh4# 0-1')
    db_session.add(game)
    await db_session.commit()

    async def engine_review(pgn):
        order.append("engine")
        return {"moves": [], "summary": {}}

    monkeypatch.setattr(analysis_service, "evaluate_pgn", engine_review)
    await analysis_service.analysis_service.analyze_full_game(db_session, game.id, force=True)
    assert order == ["end_reads", "engine"]
