"""
Nickname filter (owner request 30.11.2026, src/services/username_policy.py): names that insult or upset other players
are refused at registration, names that pose as the site's staff are reserved, and ordinary, edgy or self-ironic names -
including family names and places that merely contain a strong root - stay free.
"""

import pytest

from src.services.username_policy import offensive_name, poses_as_staff

REGISTER = "/api/v1/auth/register"


@pytest.mark.parametrize("name", [
    "fuck_you", "Fu_ck_Face", "bigFUUUCKer", "x_nigg_er", "Nigger", "niggerrr", "dumb_bitch", "KillYourself",
    "kill_yourself", "kys", "cunt", "Cuuunt", "Hitler_88", "rapist", "Dick", "Pen_Island",
    "\u0421\u0443\u043a\u0430", "\u043a\u0430\u0446\u0430\u043f_1",
    "\u0445\u0443\u0439\u043b\u043e", "\u043f1\u0437\u0434\u0435\u0446\u044c", "\u0456\u0434\u0456\u043e\u0442",
])
def test_names_that_hurt_are_refused(name):
    assert offensive_name(name), name


@pytest.mark.parametrize("name", [
    "Misha_K", "DeathKnight", "Killer_Queen", "DevilsGambit", "ChessLoser", "Scunthorpe", "Dickens", "Hancock",
    "Cockburn", "Peacock", "Therapist", "Niger", "Nigeria", "Nigel", "Assassin", "Bass_Player", "Analysis",
    "Grapes", "Essex", "\u041c\u043e\u0441\u043a\u0430\u043b\u0435\u043d\u043a\u043e",
    "\u0416\u0438\u0434\u0430\u0447\u0456\u0432", "\u041d\u0456\u0433\u0435\u0440\u0456\u044f",
    "\u041f\u0435\u0442\u0440\u043e", "Swanky", "Spice", "Raccoon",
])
def test_ordinary_and_edgy_names_stay_free(name):
    assert not offensive_name(name), name


@pytest.mark.parametrize("name", [
    "Admin_Bob", "RegenceModerator", "official-team",
    "\u0410\u0434\u043c\u0456\u043d_\u041f\u0435\u0442\u0440\u043e",
])
def test_names_that_pose_as_staff_are_reserved(name):
    assert poses_as_staff(name), name


@pytest.mark.parametrize("name", ["Badminton", "Stafford", "Supporter", "Petro"])
def test_staff_words_inside_other_words_are_free(name):
    assert not poses_as_staff(name), name


def test_registration_refuses_a_name_that_hurts(client):
    res = client.post(REGISTER, json={"username": "Dumb_Bitch", "password": "secret-test-123"})
    assert res.status_code == 422
    assert res.json()["detail"][0]["type"] == "username_offensive"


def test_registration_reserves_a_staff_name(client):
    res = client.post(REGISTER, json={"username": "Admin_Bob", "password": "secret-test-123"})
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "username_reserved"


def test_registration_accepts_an_edgy_name(client):
    assert client.post(REGISTER, json={"username": "DeathKnight", "password": "secret-test-123"}).status_code == 201
