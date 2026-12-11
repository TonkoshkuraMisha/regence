"""
The deleted name leaves the stored copies on a real PostgreSQL (task 51.2): the JSON key filters of account_names.scrub
(lower(payload ->> 'from'), attachment ->> 'white', the created_at bound) and the bulk update of games.pgn by primary key
are PostgreSQL SQL there,
which the SQLite suite (tests/test_account_name_scrub.py) cannot prove.
"""

import os

import pytest
from sqlalchemy import select

from src.models.game import Game, GameStatus
from src.models.social import Notification, Post
from src.models.user import User
from src.services import account
from src.services.pgn_export import build_pgn

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def test_anonymise_rewrites_pgn_notifications_and_cards_on_postgres(pg, real_redis):
    async with pg() as db:
        leaver, other = User(username="scrub_leaver", hashed_password="pw"), User(username="scrub_other",
                                                                                   hashed_password="pw")
        db.add_all([leaver, other])
        await db.commit()
        pgn, _ = build_pgn(["e2e4", "e7e5"], white_name="scrub_other", black_name="scrub_leaver", result="0-1")
        db.add_all([
            Game(white_player_id=other.id, black_player_id=leaver.id, status=GameStatus.COMPLETED, result="0-1",
                 pgn=pgn),
            Notification(user_id=other.id, kind="rematch", payload={"from": "scrub_leaver", "game_id": "g"}),
            Notification(user_id=other.id, kind="challenge", payload={"from": "scrub_leaverx", "code": "c"}),
            Notification(user_id=other.id, kind="post_comment", payload={"from": "SCRUB_Leaver", "post_id": 1}),
            Post(author_id=other.id, body="", attachment={"kind": "game", "ref": "1", "white": "scrub_other",
                                                          "black": "scrub_leaver"}),
        ])
        await db.commit()
        leaver_id = leaver.id
        await account.anonymise(db, leaver)

    anonymous = f"deleted_{leaver_id}"
    async with pg() as db:
        stored = (await db.execute(select(Game.pgn))).scalar_one()
        assert f'[Black "{anonymous}"]' in stored and "scrub_leaver" not in stored
        payloads = {n.kind: n.payload for n in (await db.execute(select(Notification))).scalars()}
        assert payloads == {"rematch": {"from": anonymous, "game_id": "g"},
                            "challenge": {"from": "scrub_leaverx", "code": "c"},
                            "post_comment": {"from": anonymous, "post_id": 1}}
        card = (await db.execute(select(Post.attachment))).scalar_one()
        assert card["black"] == anonymous and card["white"] == "scrub_other"
