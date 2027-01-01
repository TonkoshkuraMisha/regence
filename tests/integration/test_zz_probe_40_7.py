"""Temporary probe (not committed): CPU time on the event loop of invite starts, moves and resign finishes."""
import cProfile
import io
import os
import pstats
import random
import time

import chess
import pytest

from src.models.user import User
from src.services.game_state import state_manager
from src.services.matchmaker import matchmaker

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (os.getenv("TEST_DATABASE_URL") and os.getenv("TEST_REDIS_URL")), reason="no real backends"),
]

N = int(os.getenv("PROBE_GAMES", "30"))
PLIES = 40
PROFILE = os.getenv("PROBE_PROFILE") == "1"


async def test_probe(pg, real_redis, monkeypatch, capsys):
    from sqlalchemy.ext.asyncio import create_async_engine
    from src.db.session import make_session_factory
    _eng = create_async_engine(os.environ["TEST_DATABASE_URL"], pool_size=5)
    pg = make_session_factory(_eng)
    monkeypatch.setattr("src.services.game_state.AsyncSessionLocal", pg)
    monkeypatch.setattr("src.services.matchmaker.AsyncSessionLocal", pg, raising=False)
    monkeypatch.setattr(state_manager, "followups_inline", True)
    async with pg() as db:
        users = [User(username=f"p{i}", hashed_password="pw") for i in range(2 * N)]
        db.add_all(users)
        await db.commit()
        ids = [u.id for u in users]
    rng = random.Random(7)
    prof = {k: cProfile.Profile() for k in ("start", "move", "finish", "followup")}
    cpu = {k: 0.0 for k in prof}
    wall = {k: 0.0 for k in prof}
    count = {k: 0 for k in prof}

    async def timed(kind, coro):
        c0, w0 = time.process_time(), time.perf_counter()
        if PROFILE: prof[kind].enable()
        try:
            return await coro
        finally:
            if PROFILE: prof[kind].disable()
            cpu[kind] += time.process_time() - c0
            wall[kind] += time.perf_counter() - w0
            count[kind] += 1

    for g in range(N):
        a_id, b_id = ids[2 * g], ids[2 * g + 1]
        inv = await matchmaker.create_private_invite(user_id=a_id, username=f"p{2*g}", rating=1500,
                                                     base_time_ms=600_000, increment_ms=0, color_pref="white",
                                                     rated=True)
        async with pg() as db:
            started = await timed("start", matchmaker.start_game_from_invite(inv["code"], b_id, None, db=db))
        gid = started["game_id"]
        board = chess.Board()
        for ply in range(PLIES):
            legal = list(board.legal_moves)
            if not legal or board.is_game_over():
                break
            mv = rng.choice(legal)
            uid = a_id if ply % 2 == 0 else b_id
            res = await timed("move", state_manager.process_atomic_move(gid, uid, f"c{ply}", mv.uci(), ply))
            assert res["status"] == "success", res
            board.push(mv)
            await state_manager.queue_db_copy(gid, res)
        await state_manager.settle_followups()
        await state_manager.claim_game_end(gid, "0-1", "resignation")
        async with pg() as db:
            upd, follow = await timed("finish", state_manager.finish_game_deferred(db, gid, "0-1",
                                                                                   termination="resignation"))
        await timed("followup", follow())
    with capsys.disabled():
        for k in prof:
            n = max(count[k], 1)
            print(f"\n=== {k}: n={count[k]} cpu/op={1000*cpu[k]/n:.2f} ms wall/op={1000*wall[k]/n:.2f} ms")
            if not PROFILE: continue
            s = io.StringIO()
            pstats.Stats(prof[k], stream=s).sort_stats("cumulative").print_stats("src", 25)
            print("\n".join(l[:200] for l in s.getvalue().splitlines()[6:40]))
