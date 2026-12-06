"""
Task 35.13 (standard section 10: NFKC and confusables): a name is NFKC-normalised, and a name that only looks like a
taken one (written in Cyrillic letters that look Latin) is refused at registration.

Cyrillic letters are written as escapes so that this file stays free of Cyrillic.
"""

from sqlalchemy import select

from src.core.name_skeleton import name_skeleton
from src.models.user import User
from src.services import registration

REGISTER = "/api/v1/auth/register"
CYR_COCO = "\u0421\u043e\u0441\u043e"        # "Coco" typed with Cyrillic Es and o
CYR_TOPAZ = "\u0422\u041e\u0420\u0410\u0425"  # Te, O, Er, A, Ha - looks like "TOPAX"
PETRO = "\u041f\u0435\u0442\u0440\u043e"      # a Ukrainian name: Pe is no look-alike


def _register(client, username: str):
    return client.post(REGISTER, json={"username": username, "password": "secret-test-123"})


# --- The rule -------------------------------------------------------------------------------------

def test_cyrillic_look_alikes_share_the_skeleton_of_the_latin_name():
    assert name_skeleton(CYR_COCO) == name_skeleton("Coco") == "coco"
    assert name_skeleton(CYR_TOPAZ) == name_skeleton("topax")


def test_a_name_with_letters_that_look_nothing_alike_keeps_its_own_skeleton():
    assert name_skeleton(PETRO) != name_skeleton("Netpo")


def test_nfkc_folds_full_width_letters():
    assert name_skeleton("\uff2d\uff49\uff53\uff48\uff41") == "misha"  # full-width "Misha"


# --- The model keeps the skeleton -----------------------------------------------------------------

async def test_every_row_gets_its_skeleton(db_session):
    user = User(username="Coco", hashed_password="x")
    db_session.add(user)
    await db_session.commit()
    stored = (await db_session.execute(select(User.username_skeleton).where(User.username == "Coco"))).scalar_one()
    assert stored == "coco"
    user.username = "Bravo"
    assert user.username_skeleton == "bravo"


# --- Registration -------------------------------------------------------------------------------

def test_registration_refuses_a_name_that_looks_like_a_taken_one(client):
    assert _register(client, "Coco").status_code == 201

    response = _register(client, CYR_COCO)

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "username_confusable"


def test_the_same_name_in_another_case_stays_username_taken(client):
    assert _register(client, "Coco").status_code == 201
    assert _register(client, "COCO").json()["detail"]["code"] == "username_taken"


def test_a_ukrainian_name_is_still_welcome(client):
    assert _register(client, PETRO).status_code == 201


def test_a_look_alike_of_a_reserved_word_is_reserved(client):
    cyr_bot = "\u0412\u041e\u0422"  # Cyrillic Ve, O, Te - looks like "BOT", a reserved word
    assert registration.is_reserved(cyr_bot)
    assert _register(client, cyr_bot).json()["detail"]["code"] == "username_reserved"


def test_registration_stores_the_nfkc_form(client):
    response = _register(client, "\uff2d\uff49\uff53\uff48\uff41_1")  # full-width "Misha" + "_1"
    assert response.status_code == 201
    assert response.json()["username"] == "Misha_1"
