"""
A new password may not be a common one or the player's own name (task 41.30, owner's request of 06.12.2026): the rule
itself, and every way a password is set - registration, the change in settings and the reset by e-mail link - through
real HTTP requests. Sign-in with an existing password is not affected.
"""

import pytest

from src.services import password_policy
from tests import test_email_links
from tests.test_email_links import API, PASSWORD, auth, link_token, verified, with_password

# The e-mail capture fixture of the e-mail link tests (letters land in a list instead of SMTP).
outbox = test_email_links.outbox

REFUSED = "password_too_common"
# An uncommon password that every check accepts (a plain phrase, so the secret scanner does not take it for a key).
ACCEPTED = "knight on f five"


@pytest.mark.parametrize("password", ["password123", "QWERTY123", "  iloveyou1  ", "regence123", "checkmate"])
def test_common_passwords_are_refused_ignoring_case_and_spaces(password):
    assert password_policy.is_too_common(password)


def test_the_own_name_is_refused_and_an_uncommon_password_passes():
    assert password_policy.is_too_common("HungryLion84", username="hungrylion84")
    assert not password_policy.is_too_common(ACCEPTED, username="hungrylion84")


def test_the_backend_image_carries_the_list():
    # The image copies only the data folders it names; without this line every registration would fail in production.
    from pathlib import Path

    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY data/security ./data/security" in dockerfile


def test_the_list_is_loaded_and_holds_only_lowercase_long_entries():
    common = password_policy.common_passwords()
    assert len(common) > 30_000
    assert all(entry == entry.lower() and len(entry) >= 8 for entry in common)


def test_registration_refuses_a_common_password_and_creates_nothing(client):
    refused = client.post("/api/v1/auth/register",
                          json={"username": "HungryLion84", "password": "qwerty123", "accept_terms": True})
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == REFUSED
    name_as_password = client.post("/api/v1/auth/register",
                                   json={"username": "HungryLion84", "password": "HungryLion84", "accept_terms": True})
    assert name_as_password.status_code == 400 and name_as_password.json()["detail"]["code"] == REFUSED
    # Nothing was created: the same name registers with a good password.
    ok = client.post("/api/v1/auth/register",
                     json={"username": "HungryLion84", "password": ACCEPTED, "accept_terms": True})
    assert ok.status_code == 201


async def test_password_change_refuses_a_common_password(client, db_session, test_user_1, token_user_1):
    await with_password(db_session, test_user_1)
    refused = client.post("/api/v1/auth/change-password", headers=auth(token_user_1),
                          json={"current_password": PASSWORD, "new_password": "password123"})
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == REFUSED
    # The old password still works.
    login = client.post("/api/v1/auth/login", data={"username": test_user_1.username, "password": PASSWORD})
    assert login.status_code == 200


async def test_reset_refuses_a_common_password_and_keeps_the_link(client, db_session, test_user_1, token_user_1,
                                                                   outbox):
    await verified(client, db_session, test_user_1, token_user_1, outbox)
    assert client.post(f"{API}/password-reset", json={"email": "alice@example.com"}).status_code == 202
    token = link_token(outbox[-1][2])
    refused = client.post(f"{API}/password-reset/confirm", json={"token": token, "new_password": "iloveyou1"})
    assert refused.status_code == 400 and refused.json()["detail"]["code"] == REFUSED
    # The link was not used up by the refusal: a good password goes through with it.
    ok = client.post(f"{API}/password-reset/confirm", json={"token": token, "new_password": ACCEPTED})
    assert ok.status_code == 204
