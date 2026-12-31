# --- FILE: tests/test_study_room.py ---
"""Joint analysis (task 17.3): the host's board, version polling, chat, a question with answers, club materials."""

from src.services import study_materials

API = "/api/v1/study"
AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_host_board_and_polling(client, token_user_1, token_user_2):
    created = client.post(API, headers=auth(token_user_1)).json()
    code = created["code"]
    assert created["is_host"] is True
    first = client.get(f"{API}/{code}", headers=auth(token_user_2)).json()
    assert first["is_host"] is False and first["board"]["fen"].startswith("rnbqkbnr")
    assert client.get(f"{API}/{code}", params={"since": first["version"]}, headers=auth(token_user_2)).status_code == 204

    board = {"fen": AFTER_E4, "last_move": "e2e4", "arrows": [{"from": "e7", "to": "e5", "color": "red"},
                                                              {"from": "zz", "to": "e5"}],
             "highlights": [{"square": "d5", "tone": "dark"}], "ghost": {"square": "f6", "piece": "bN"}}
    foreign = client.put(f"{API}/{code}/board", json=board, headers=auth(token_user_2)).json()
    assert foreign["detail"]["code"] == "study_host_only"
    updated = client.put(f"{API}/{code}/board", json=board, headers=auth(token_user_1)).json()
    assert updated["board"]["arrows"] == [{"from": "e7", "to": "e5", "color": "red"}]   # invalid arrow dropped
    seen = client.get(f"{API}/{code}", params={"since": first["version"]}, headers=auth(token_user_2)).json()
    assert seen["board"]["fen"] == AFTER_E4 and seen["board"]["ghost"] == {"square": "f6", "piece": "bN"}
    assert "player2" in seen["participants"]
    bad = client.put(f"{API}/{code}/board", json={"fen": "8/8/8/8/8/8/8/8 w - - 0 1"}, headers=auth(token_user_1))
    assert bad.json()["detail"]["code"] == "study_bad_position"


def test_chat_and_questions(client, token_user_1, token_user_2):
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    chat = client.post(f"{API}/{code}/chat", json={"text": "  Why   not d4? "}, headers=auth(token_user_2)).json()
    assert chat["chat"][-1] == {"from": "player2", "text": "Why not d4?", "at": chat["chat"][-1]["at"], "mine": True}

    bad = client.post(f"{API}/{code}/question", json={"kind": "move", "correct": ["e2e5"]}, headers=auth(token_user_1))
    assert bad.json()["detail"]["code"] == "study_bad_question"
    asked = client.post(f"{API}/{code}/question", json={"kind": "move", "prompt": "Your move?", "correct": ["e2e4", "d2d4"],
                                                         "seconds": 30}, headers=auth(token_user_1)).json()
    assert asked["question"]["correct"] == ["e2e4", "d2d4"]                      # the host sees the answer
    student_view = client.get(f"{API}/{code}", headers=auth(token_user_2)).json()
    assert "correct" not in student_view["question"]                              # the student does not
    answered = client.post(f"{API}/{code}/answer", json={"answer": "d2d4"}, headers=auth(token_user_2)).json()
    assert answered["my_answer"] == "d2d4"
    again = client.post(f"{API}/{code}/answer", json={"answer": "e2e4"}, headers=auth(token_user_2))
    assert again.json()["detail"]["code"] == "study_question_closed"
    host = client.get(f"{API}/{code}", headers=auth(token_user_1)).json()
    assert list(host["answers"].values())[0]["correct"] is True
    revealed = client.post(f"{API}/{code}/reveal", headers=auth(token_user_1)).json()
    assert revealed["question"]["revealed"] is True
    assert client.get(f"{API}/{code}", headers=auth(token_user_2)).json()["question"]["correct"] == ["e2e4", "d2d4"]

    choice = client.post(f"{API}/{code}/question", json={"kind": "choice", "options": ["Fork", "Pin"], "correct": 1},
                         headers=auth(token_user_1)).json()
    assert choice["answers"] == {}                                                 # new question - answers reset


def test_a_list_or_dict_where_a_square_goes_is_dropped_and_the_ghost_is_rebuilt(client, token_user_1):
    """Task 39.241: a list in a square field was hashed and raised TypeError (a 500); a ghost was stored as sent."""
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    board = {"fen": AFTER_E4,
             "arrows": [{"from": [], "to": "e4"}, {"from": "e2", "to": {"x": 1}}, {"from": "e2", "to": "e4", "color": []}],
             "highlights": [{"square": ["d5"]}, {"square": "d5", "tone": {}}],
             "ghost": {"square": "f6", "piece": "bN", "padding": "x" * 50_000}}
    sent = client.put(f"{API}/{code}/board", json=board, headers=auth(token_user_1))
    assert sent.status_code == 200, sent.text
    shown = sent.json()["board"]
    assert shown["arrows"] == [{"from": "e2", "to": "e4", "color": "green"}]
    assert shown["highlights"] == [{"square": "d5", "tone": "light"}]
    assert shown["ghost"] == {"square": "f6", "piece": "bN"}                        # only its two fields are kept
    for piece in ("wKx", ["wK"], "zz"):
        board["ghost"] = {"square": "f6", "piece": piece}
        assert client.put(f"{API}/{code}/board", json=board, headers=auth(token_user_1)).json()["board"]["ghost"] is None
    board["ghost"] = {"square": [], "piece": "bN"}
    assert client.put(f"{API}/{code}/board", json=board, headers=auth(token_user_1)).json()["board"]["ghost"] is None


def test_missing_room(client, token_user_1):
    assert client.get(f"{API}/nope1234", headers=auth(token_user_1)).status_code == 404


def test_materials(client, token_user_1, token_user_2):
    lesson = {"steps": [{"type": "text", "fen": AFTER_E4, "text": {"en": "a", "uk": "a"}}]}
    saved = client.post(f"{API}/materials", json={"title": " Review  e4 ", "lesson": lesson}, headers=auth(token_user_1))
    assert saved.status_code == 201 and saved.json()["title"] == "Review e4"
    listed = client.get(f"{API}/materials", headers=auth(token_user_1)).json()["materials"]
    assert [m["title"] for m in listed] == ["Review e4"]
    assert client.get(f"{API}/materials/{saved.json()['id']}", headers=auth(token_user_1)).json()["lesson"] == lesson
    assert client.get(f"{API}/materials/{saved.json()['id']}", headers=auth(token_user_2)).status_code == 404
    empty = client.post(f"{API}/materials", json={"title": "x", "lesson": {"steps": []}}, headers=auth(token_user_1))
    assert empty.json()["detail"]["code"] == "study_bad_material"


def test_materials_are_capped_and_a_delete_frees_a_place(client, monkeypatch, token_user_1, token_user_2):
    """Task 39.240: an owner keeps at most MAX_MATERIALS; a save past it is 409, the owner's delete frees a place."""
    monkeypatch.setattr(study_materials, "MAX_MATERIALS", 2)
    lesson = {"steps": [{"type": "text", "fen": AFTER_E4, "text": {"en": "a", "uk": "a"}}]}
    ids = [client.post(f"{API}/materials", json={"title": f"L{i}", "lesson": lesson}, headers=auth(token_user_1))
           .json()["id"] for i in range(2)]
    full = client.post(f"{API}/materials", json={"title": "L2", "lesson": lesson}, headers=auth(token_user_1))
    assert full.status_code == 409
    assert full.json()["detail"] == {"code": "study_materials_full", "message": full.json()["detail"]["message"],
                                     "params": {"max": 2}}
    listed = client.get(f"{API}/materials", headers=auth(token_user_1)).json()
    assert [m["title"] for m in listed["materials"]] == ["L1", "L0"] and listed["max"] == 2
    assert set(listed["materials"][0]) == {"id", "title", "created_at"}            # never the lesson's JSON
    assert client.delete(f"{API}/materials/{ids[0]}", headers=auth(token_user_2)).status_code == 404  # not theirs
    assert client.delete(f"{API}/materials/{ids[0]}", headers=auth(token_user_1)).status_code == 204
    assert client.delete(f"{API}/materials/{ids[0]}", headers=auth(token_user_1)).status_code == 404  # already gone
    again = client.post(f"{API}/materials", json={"title": "L2", "lesson": lesson}, headers=auth(token_user_1))
    assert again.status_code == 201
    assert client.post(f"{API}/materials", json={"title": "L3", "lesson": lesson},
                       headers=auth(token_user_2)).status_code == 201       # the cap is per owner


async def test_a_child_gets_no_chat_in_any_answer(client, db_session, test_user_2, token_user_1, token_user_2):
    """Task 39.15: the replies to the host's and participants' actions carry the whole room - not the chat for a child."""
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    client.post(f"{API}/{code}/chat", json={"text": "hello all"}, headers=auth(token_user_1))
    client.post(f"{API}/{code}/question", json={"kind": "choice", "options": ["a", "b"], "correct": 0, "seconds": 60},
                headers=auth(token_user_1))
    test_user_2.kid_mode = True
    await db_session.commit()
    answered = client.post(f"{API}/{code}/answer", json={"answer": 0}, headers=auth(token_user_2))
    assert answered.status_code == 200 and answered.json()["chat"] == []
    assert client.get(f"{API}/{code}", headers=auth(token_user_2)).json()["chat"] == []
    assert client.get(f"{API}/{code}", headers=auth(token_user_1)).json()["chat"][-1]["text"] == "hello all"


async def test_room_chat_follows_the_chat_ban_and_the_insult_filter(client, db_session, test_user_2, token_user_1,
                                                                    token_user_2):
    from datetime import UTC, datetime, timedelta

    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    insult = client.post(f"{API}/{code}/chat", json={"text": "you idiot"}, headers=auth(token_user_2))
    assert insult.status_code == 400 and insult.json()["detail"]["code"] == "text_offensive"
    test_user_2.chat_banned_until = datetime.now(UTC) + timedelta(days=1)
    await db_session.commit()
    banned = client.post(f"{API}/{code}/chat", json={"text": "hi"}, headers=auth(token_user_2))
    assert banned.status_code == 403 and banned.json()["detail"]["code"] == "writing_banned"
    assert client.get(f"{API}/{code}", headers=auth(token_user_1)).json()["chat"] == []


async def test_polling_never_rewrites_the_room():
    """Presence is a separate hash: a poll between someone's read and write cannot wipe their chat line."""
    from src.services import study_room

    created = await study_room.create(1, "host")
    code = created["code"]
    await study_room.say(code, 2, "guest", "first")
    before = await study_room._load(code)
    await study_room.poll(code, 3, "watcher", 0)
    assert await study_room._load(code) == before
    assert (await study_room.poll(code, 1, "host", 0))["participants"] == ["host", "watcher"]


async def test_an_answer_is_an_option_or_a_move_never_text(client, db_session, test_user_1, token_user_1, token_user_2):
    """
    Task 39.62 (cold audit 10.12): an answer used to be any string of any length, stored and shown to the host (who may
    be a child) past every filter. Now it is a choice's index or a legal UCI move on the room's board.
    """
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    client.post(f"{API}/{code}/question", json={"kind": "move", "correct": ["e2e4"]}, headers=auth(token_user_1))
    for bad in ("you are stupid", "e2e5", 3, "x" * 300):
        refused = client.post(f"{API}/{code}/answer", json={"answer": bad}, headers=auth(token_user_2))
        assert refused.status_code in (400, 422), bad
        if refused.status_code == 400:
            assert refused.json()["detail"]["code"] == "study_bad_answer"
    assert client.post(f"{API}/{code}/answer", json={"answer": "e2e4"}, headers=auth(token_user_2)).status_code == 200

    client.post(f"{API}/{code}/question", json={"kind": "choice", "options": ["Fork", "Pin"], "correct": 1},
                headers=auth(token_user_1))
    for bad in (2, -1, "Pin", True):
        refused = client.post(f"{API}/{code}/answer", json={"answer": bad}, headers=auth(token_user_2))
        assert refused.status_code in (400, 422), bad

    # A child host asks a move question, but writes no text the room reads.
    test_user_1.kid_mode = True
    await db_session.commit()
    texted = client.post(f"{API}/{code}/question", json={"kind": "move", "prompt": "Find it", "correct": ["e2e4"]},
                         headers=auth(token_user_1))
    assert texted.json()["detail"]["code"] == "chat_kid_mode"
    plain = client.post(f"{API}/{code}/question", json={"kind": "move", "correct": ["e2e4"]}, headers=auth(token_user_1))
    assert plain.status_code == 200


async def test_a_child_reads_question_text_only_from_a_host_the_child_follows(client, db_session, test_user_1, test_user_2,
                                                                              token_user_1, token_user_2):
    """Task 43.2: the host's prompt and options are another player's text - a child gets them only from a trusted host."""
    from src.models.social import Follow

    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    client.post(f"{API}/{code}/question", json={"kind": "choice", "prompt": "What is it?", "options": ["Fork", "Pin"],
                                                 "correct": 0, "seconds": 60}, headers=auth(token_user_1))
    test_user_2.kid_mode = True
    await db_session.commit()
    stranger = client.get(f"{API}/{code}", headers=auth(token_user_2)).json()["question"]
    assert (stranger["prompt"], stranger["options"], stranger["text_hidden"]) == ("", ["", ""], True)
    answered = client.post(f"{API}/{code}/answer", json={"answer": 1}, headers=auth(token_user_2))
    assert answered.status_code == 200 and answered.json()["question"]["text_hidden"] is True   # still answers it

    db_session.add(Follow(follower_id=test_user_2.id, followee_id=test_user_1.id))
    await db_session.commit()
    trusted = client.get(f"{API}/{code}", headers=auth(token_user_2)).json()["question"]
    assert (trusted["prompt"], trusted["options"]) == ("What is it?", ["Fork", "Pin"]) and "text_hidden" not in trusted


async def test_a_child_name_in_the_room_is_masked_for_a_stranger(client, db_session, test_user_2, token_user_1, token_user_2):
    """Task 43.2: present players and answers name a child only to those the child follows, as the site's tables do."""
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    client.post(f"{API}/{code}/question", json={"kind": "move", "correct": ["e2e4"], "seconds": 60},
                headers=auth(token_user_1))
    test_user_2.kid_mode = True
    await db_session.commit()
    assert client.get(f"{API}/{code}", headers=auth(token_user_2)).json()["participants"] == [test_user_2.username]
    client.post(f"{API}/{code}/answer", json={"answer": "e2e4"}, headers=auth(token_user_2))
    host = client.get(f"{API}/{code}", headers=auth(token_user_1)).json()
    assert test_user_2.username not in host["participants"] and None in host["participants"]
    assert [a["name"] for a in host["answers"].values()] == [None]
    assert "host_id" not in host


async def test_a_full_room_refuses_a_newcomer_but_not_the_host(client, monkeypatch, token_user_1, token_user_2):
    from src.services import study_room

    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    monkeypatch.setattr(study_room, "MAX_PARTICIPANTS", 1)
    assert client.get(f"{API}/{code}", headers=auth(token_user_1)).status_code == 200      # the host is the one present
    refused = client.get(f"{API}/{code}", headers=auth(token_user_2))
    assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "study_room_full")
    assert client.get(f"{API}/{code}", headers=auth(token_user_1)).status_code == 200


async def test_a_full_room_still_lets_back_a_player_admitted_before(client, monkeypatch, token_user_1, token_user_2):
    """The review of #813: a student back from a hidden tab (out of the presence window) is not a newcomer."""
    from src.services import study_room

    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    assert client.get(f"{API}/{code}", headers=auth(token_user_2)).status_code == 200
    monkeypatch.setattr(study_room, "PRESENCE_S", 0)               # the student's presence has lapsed
    monkeypatch.setattr(study_room, "MAX_PARTICIPANTS", 0)
    assert client.get(f"{API}/{code}", headers=auth(token_user_2)).status_code == 200


def test_masking_leaves_the_board_alone_and_answers_carry_no_player_id(client, token_user_1, token_user_2):
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    client.put(f"{API}/{code}/board", json={"fen": AFTER_E4, "arrows": [{"from": "e2", "to": "e4", "color": "green"}]},
               headers=auth(token_user_1))
    client.post(f"{API}/{code}/question", json={"kind": "move", "correct": ["d7d5"], "seconds": 60},
                headers=auth(token_user_1))
    client.post(f"{API}/{code}/answer", json={"answer": "d7d5"}, headers=auth(token_user_2))
    host = client.get(f"{API}/{code}", headers=auth(token_user_1)).json()
    assert host["board"]["arrows"][0]["from"] == "e2"
    assert list(host["answers"]) == ["0"] and host["answers"]["0"]["name"] == "player2"


async def _block(db_session, blocker_id: int, blocked_id: int) -> None:
    from src.models.social import Block
    db_session.add(Block(blocker_id=blocker_id, blocked_id=blocked_id))
    await db_session.commit()


async def test_a_host_s_block_closes_the_room_to_the_blocked_player(client, db_session, test_user_1, test_user_2,
                                                                     token_user_1, token_user_2):
    """
    Task 39.92: a host who blocked a participant is not read by them and cannot be read by them - every participant
    action of the blocked player (poll, chat, answer) is study_room_not_found, which does not tell them about the block,
    and they are not marked present; the host cannot remove a participant any other way.
    """
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    client.post(f"{API}/{code}/question", json={"kind": "choice", "options": ["a", "b"], "correct": 0, "seconds": 60},
                headers=auth(token_user_1))
    client.post(f"{API}/{code}/chat", json={"text": "before the block"}, headers=auth(token_user_2))
    client.post(f"{API}/{code}/answer", json={"answer": 1}, headers=auth(token_user_2))
    client.get(f"{API}/{code}", headers=auth(token_user_2))
    assert "player2" in client.get(f"{API}/{code}", headers=auth(token_user_1)).json()["participants"]
    await _block(db_session, test_user_1.id, test_user_2.id)
    refusals = [client.get(f"{API}/{code}", headers=auth(token_user_2)),
                client.post(f"{API}/{code}/chat", json={"text": "hello"}, headers=auth(token_user_2)),
                client.post(f"{API}/{code}/answer", json={"answer": 0}, headers=auth(token_user_2))]
    assert [(r.status_code, r.json()["detail"]["code"]) for r in refusals] == [(404, "study_room_not_found")] * 3
    # The refused poll dropped the player from those present at once; their stored line and answer are not shown.
    host = client.get(f"{API}/{code}", headers=auth(token_user_1)).json()
    assert "player2" not in host["participants"] and host["chat"] == [] and host["answers"] == {}
    # The host-only actions are not touched by the rule.
    assert client.post(f"{API}/{code}/reveal", headers=auth(token_user_1)).status_code == 200


async def test_a_participant_who_blocked_the_host_is_told_so(client, db_session, test_user_1, test_user_2, token_user_1,
                                                              token_user_2):
    """Task 39.92: the player who blocked the host gets contact_you_blocked, like every other channel."""
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    await _block(db_session, test_user_2.id, test_user_1.id)
    refused = client.get(f"{API}/{code}", headers=auth(token_user_2))
    assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "contact_you_blocked")


async def test_participants_with_a_block_do_not_read_each_other_in_the_chat(client, db_session, test_user_1, test_user_2,
                                                                             token_user_1, token_user_2):
    """
    Task 39.92: two participants with a block between them stay in the host's room, but neither reads the other's chat
    lines, in any reply (as the arena chat, blocked_among); the host reads both. The author's id never leaves the server.
    """
    from src.core.security import create_user_token
    from src.models.user import User
    third = User(username="player3", hashed_password="x")
    db_session.add(third)
    await db_session.commit()
    token_3 = create_user_token(third)
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    client.post(f"{API}/{code}/chat", json={"text": "from two"}, headers=auth(token_user_2))
    await _block(db_session, third.id, test_user_2.id)
    said = client.post(f"{API}/{code}/chat", json={"text": "from three"}, headers=auth(token_3)).json()
    assert [line["text"] for line in said["chat"]] == ["from three"]
    assert [line["text"] for line in client.get(f"{API}/{code}", headers=auth(token_user_2)).json()["chat"]] == ["from two"]
    host = client.get(f"{API}/{code}", headers=auth(token_user_1))
    assert [line["text"] for line in host.json()["chat"]] == ["from two", "from three"]
    assert "from_id" not in host.text and "from_id" not in client.get(f"{API}/{code}", headers=auth(token_3)).text


def test_a_move_question_needs_a_list_of_moves_kept_once(client, token_user_1):
    """Task 39.93: a move question with a number for its answer is study_bad_question (it was a 500); repeats are kept once."""
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    bad = client.post(f"{API}/{code}/question", json={"kind": "move", "correct": 1}, headers=auth(token_user_1))
    assert (bad.status_code, bad.json()["detail"]["code"]) == (400, "study_bad_question")
    long = client.post(f"{API}/{code}/question", json={"kind": "move", "correct": ["e2e4"] * 219}, headers=auth(token_user_1))
    assert long.status_code == 422
    asked = client.post(f"{API}/{code}/question", json={"kind": "move", "correct": ["e2e4", "e2e4", "d2d4"]},
                        headers=auth(token_user_1)).json()
    assert asked["question"]["correct"] == ["e2e4", "d2d4"]


def test_an_answer_after_the_deadline_is_refused(client, monkeypatch, token_user_1, token_user_2):
    """Task 39.93 (gate 4): the question's deadline by the room's clock - one second past it, the answer is closed."""
    from src.services import study_room
    now = [1_000_000.0]
    monkeypatch.setattr(study_room, "_now", lambda: now[0])
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    client.post(f"{API}/{code}/question", json={"kind": "choice", "options": ["a", "b"], "correct": 0, "seconds": 30},
                headers=auth(token_user_1))
    client.get(f"{API}/{code}", headers=auth(token_user_2))
    now[0] += 31
    late = client.post(f"{API}/{code}/answer", json={"answer": 0}, headers=auth(token_user_2))
    assert late.json()["detail"]["code"] == "study_question_closed"


def test_a_host_keeps_at_most_rooms_per_host_rooms(client, token_user_1, token_user_2):
    """Task 39.202: every POST made a new room with no cap, so one account could fill Redis. Past ROOMS_PER_HOST the
    host's oldest room closes (its presence hash too); the newer ones stay."""
    from src.db import redis as redis_module
    from src.services import study_room

    codes = [client.post(API, headers=auth(token_user_1)).json()["code"]]
    assert client.get(f"{API}/{codes[0]}", headers=auth(token_user_2)).status_code == 200   # polled: presence hash
    assert f"study:{codes[0]}:seen" in redis_module.redis_client.store
    for _ in range(study_room.ROOMS_PER_HOST):
        created = client.post(API, headers=auth(token_user_1))
        assert created.status_code == 201
        codes.append(created.json()["code"])
    gone = client.get(f"{API}/{codes[0]}", headers=auth(token_user_2))
    assert gone.status_code == 404 and gone.json()["detail"]["code"] == "study_room_not_found"
    assert client.get(f"{API}/{codes[-1]}", headers=auth(token_user_2)).status_code == 200
    live = [key for key in redis_module.redis_client.kv if key.startswith("study:") and key.count(":") == 1]
    assert len(live) == study_room.ROOMS_PER_HOST
    assert f"study:{codes[0]}:seen" not in redis_module.redis_client.store


async def test_no_room_route_holds_a_database_transaction_across_redis(client, token_user_1, token_user_2, monkeypatch):
    """
    Task 39.244 (as the arena chat in 39.236): the room's routes went to Redis - a WATCH/MULTI loop that can retry and
    sleep - inside the request's open read transaction, so a class answering at once held a pool connection per student.
    """
    from src.db.session import get_db
    from src.main import app
    from src.services import study_room
    original = app.dependency_overrides[get_db]
    opened: list = []
    seen: list[tuple[str, bool]] = []

    async def tracked():
        async for session in original():
            opened.append(session)
            yield session

    def watched(name):
        real = getattr(study_room, name)

        async def call(*args, **kwargs):
            seen.append((name, opened[-1].in_transaction()))
            return await real(*args, **kwargs)
        return call

    monkeypatch.setitem(app.dependency_overrides, get_db, tracked)
    for name in ("create", "host_of", "set_board", "say", "ask", "answer", "reveal", "_present"):
        monkeypatch.setattr(study_room, name, watched(name))
    code = client.post(API, headers=auth(token_user_1)).json()["code"]
    host, student = auth(token_user_1), auth(token_user_2)
    assert client.get(f"{API}/{code}", headers=student).status_code == 200          # the poll admits the student
    assert client.put(f"{API}/{code}/board", json={"fen": AFTER_E4}, headers=host).status_code == 200
    assert client.post(f"{API}/{code}/chat", json={"text": "hello"}, headers=student).status_code == 200
    assert client.post(f"{API}/{code}/question", json={"kind": "move", "correct": ["e7e5"]},
                       headers=host).status_code == 200
    assert client.post(f"{API}/{code}/answer", json={"answer": "e7e5"}, headers=student).status_code == 200
    assert client.post(f"{API}/{code}/reveal", headers=host).status_code == 200
    assert {name for name, _ in seen} >= {"create", "host_of", "set_board", "say", "ask", "answer", "reveal", "_present"}
    assert [entry for entry in seen if entry[1]] == []
