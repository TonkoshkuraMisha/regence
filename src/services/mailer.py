# --- FILE: src/services/mailer.py ---
"""
Sending e-mails (task 17.5) via standard SMTP: any transactional mail provider (Brevo, Amazon SES,
Postmark, Mailgun...) or your own server fits -- only the SMTP_* variables in .env change. Without SMTP_HOST the e-mail is
not sent
but written to the log together with the link: this is how development and tests work.

The e-mail texts are here, in the two interface languages (en, uk): an e-mail is read outside the client, the frontend
catalogues are unavailable to it.
This is a deliberate exception to the rule "not a single player-facing string on the server".

Who calls it: src/services/email_links.py -- address confirmation and password reset (it also issues the one-time link
and passes it to the template), and the notice to the old address when a new one replaces it or it is unlinked (task
39.126). Settings (src/core/config.py): SMTP_HOST, SMTP_PORT, SMTP_STARTTLS, SMTP_USER,
SMTP_PASSWORD, MAIL_FROM.

Delivery (task 41.1): password resets, address confirmations and guardian consents hang on these letters, so a letter is
not sent once and forgotten. send() queues it as the Celery task send_mail (src/worker/tasks.py, through
src/services/task_dispatch.py); the worker delivers it (deliver) and retries a temporary failure - a network error, a 4xx
answer - after MAIL_RETRY_BASE_S, doubling up to MAIL_RETRY_MAX_S, at most MAIL_MAX_RETRIES times. A permanent refusal
(a 5xx answer: no such mailbox, refused) is not retried - only logged (the address in the log is masked, task 41.12).
With the broker down the letter goes directly, as before. Addresses the provider later reports as permanently
undeliverable or complaining (Brevo's webhook, src/services/mail_suppression.py) get no more letters: send() checks
them first, in a session of its own.

The queued body is sealed (task 39.24, seal_queued_body / open_queued_body with src/core/secret_box.py): a letter carries a
one-time link, and the broker is Redis with an append-only file on disk, where a plain body would keep the link for as
long as the file lives. Only the worker opens it, right before delivery.
"""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from typing import Literal

from celery.exceptions import SoftTimeLimitExceeded

from src.core.config import settings
from src.core.executors import run_network
from src.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

Language = Literal["en", "uk"]
LANGUAGES: tuple[Language, ...] = ("en", "uk")
Kind = Literal["verify", "reset", "club_consent", "club_table_consent", "guardian_code", "address_in_use",
               "address_changed", "address_removed"]

# E-mail kind -> language -> (subject, body). Template parameters: {username} -- the player's name, {link} -- the one-time
# link,
# {hours} -- its validity period in hours (from EMAIL_VERIFY_TTL_S and PASSWORD_RESET_TTL_S, computed by email_links.py);
# the guardian's consents (tasks 36.2b, 41.34) also have {club}, {coach} and {days}; a new guardian code (task 41.11) -
# {username}, {link} and {hours}.
TEMPLATES: dict[Kind, dict[Language, tuple[str, str]]] = {
    # The account's address moved to another one (task 39.126): the old address hears of it, so an owner whose account an
    # intruder moved to their own address learns it. {username} and {address} - the new address, masked. No link: the
    # letter can be forwarded or read by anyone without giving them a way to act on the account.
    "address_changed": {
        "en": ("The e-mail of your regence account was changed",
               "Hello, {username}!\n\nThe e-mail of your regence account was changed from this address to {address}. "
               "If it was you, nothing needs to be done.\n\nIf it was not you, sign in, change your password at once "
               "in the settings (this signs every other device out) and link your own address again. The account's "
               "letters now go to the new address, so a password reset would not reach you here."),
        "uk": ("E-mail вашого акаунта regence змінено",
               "Вітаємо, {username}!\n\nE-mail вашого акаунта regence змінено з цієї адреси на {address}. Якщо це "
               "були ви, нічого робити не треба.\n\nЯкщо ні, увійдіть, одразу змініть пароль у налаштуваннях (це "
               "виведе всі інші пристрої) і знову прив'яжіть свою адресу. Листи акаунта тепер ідуть на нову адресу, "
               "тож скидання пароля сюди вже не прийде."),
    },
    # Someone asked to link an address that another account already uses (task 45.16, C-8): the answer on the site is
    # the same as for a free address, and the owner of the address is told here instead. No {username}: the asker's name
    # is not given to the address's owner.
    "address_in_use": {
        "en": ("This address is already linked on regence",
               "Hello!\n\nSomeone asked to link this e-mail to a regence account, but it is already linked to another "
               "account. If it was you, sign in to that account instead (\"Forgot your password?\" sends a link here). If "
               "it was not you, just ignore this letter: nothing has changed."),
        "uk": ("Ця адреса вже прив'язана в regence",
               "Вітаємо!\n\nХтось попросив прив'язати цей e-mail до акаунта regence, але він уже прив'язаний до іншого "
               "акаунта. Якщо це були ви, увійдіть у той акаунт («Забули пароль?» надішле посилання сюди). Якщо ні, просто "
               "проігноруйте лист: нічого не змінилося."),
    },
    # The account's address was unlinked (review of task 39.126): the same notice, so an intruder cannot remove the owner's
    # address first and bind their own after it unheard. {username} only; no link.
    "address_removed": {
        "en": ("The e-mail of your regence account was unlinked",
               "Hello, {username}!\n\nThis address was unlinked from your regence account. If it was you, nothing needs "
               "to be done.\n\nIf it was not you, sign in, change your password at once in the settings (this signs "
               "every other device out) and link this address again: without a linked address a forgotten password "
               "cannot be reset by e-mail."),
        "uk": ("E-mail вашого акаунта regence відв'язано",
               "Вітаємо, {username}!\n\nЦю адресу відв'язано від вашого акаунта regence. Якщо це були ви, нічого "
               "робити не треба.\n\nЯкщо ні, увійдіть, одразу змініть пароль у налаштуваннях (це виведе всі інші "
               "пристрої) і знову прив'яжіть цю адресу: без прив'язаної адреси забутий пароль листом не скинути."),
    },
    "verify": {
        "en": ("Confirm your e-mail for regence",
               "Hello, {username}!\n\nTo confirm this address for your regence account, open the link:\n{link}\n\n"
               "The link works for {hours} h. If you did not ask for it, just ignore this letter."),
        "uk": ("Підтвердіть e-mail для regence",
               "Вітаємо, {username}!\n\nЩоб підтвердити цю адресу для акаунта regence, відкрийте посилання:\n{link}\n\n"
               "Посилання діє {hours} год. Якщо ви цього не просили, просто проігноруйте лист."),
    },
    "reset": {
        "en": ("Reset your regence password",
               "Hello, {username}!\n\nTo set a new password, open the link:\n{link}\n\n"
               "The link works for {hours} h and only once. If you did not ask to reset the password, ignore this "
               "letter: your password stays the same."),
        "uk": ("Скидання пароля regence",
               "Вітаємо, {username}!\n\nЩоб задати новий пароль, відкрийте посилання:\n{link}\n\n"
               "Посилання діє {hours} год і лише один раз. Якщо ви не просили скинути пароль, проігноруйте лист: "
               "пароль не зміниться."),
    },
    "club_consent": {
        "en": ("A coaching club for {username} on regence: your consent",
               "Hello!\n\n{username} (an account in kid mode, registered with this address) wants to study in the "
               "coaching club \"{club}\" of the coach {coach}. In kid mode a child is in a club only with a guardian's "
               "consent, also when kid mode was turned on after the child joined. In a club the coach gives homework and "
               "sees the child's progress: lessons, puzzle themes, ratings and how many games were played. The coach does "
               "not get the child's e-mail or messages.\n\nTo allow it, open the link:\n{link}\n\nThe link works for "
               "{days} days and only once. If you do not allow it, just ignore this letter: the child will not be in the "
               "club."),
        "uk": ("Тренерський клуб для {username} на regence: ваша згода",
               "Вітаємо!\n\n{username} (акаунт у дитячому режимі, зареєстрований із цією адресою) хоче навчатися в "
               "тренерському клубі «{club}» тренера {coach}. У дитячому режимі дитина буває в клубі лише зі згоди "
               "опікуна, зокрема коли режим увімкнули вже після вступу. У клубі тренер дає домашні завдання й бачить "
               "прогрес дитини: уроки, теми задач, рейтинги й кількість партій. Тренер не отримує e-mail дитини і її "
               "листування.\n\nЩоб дозволити, відкрийте посилання:\n{link}\n\nПосилання діє {days} днів і лише один "
               "раз. Якщо не дозволяєте, просто проігноруйте лист: дитини не буде в клубі."),
    },
    "club_table_consent": {
        "en": ("{username}'s results on the site of the club \"{club}\": your consent",
               "Hello!\n\nThe coach {coach} of the club \"{club}\" on regence asks to show the results of {username} (an "
               "account in kid mode, registered with this address) in the club's table on the club's own website: the "
               "player name, ratings and the number of games, wins, draws and losses of the last 30 days. No e-mail, "
               "messages or other personal data are shown.\n\nTo allow it, open the link:\n{link}\n\nThe link works "
               "for {days} days and only once. If you do not allow it, just ignore this letter: the child stays in the "
               "club, but not in that table. You can withdraw the consent at any time: ask the coach."),
        "uk": ("Результати {username} на сайті клубу «{club}»: ваша згода",
               "Вітаємо!\n\nТренер {coach} клубу «{club}» на regence просить показувати результати {username} (акаунт "
               "у дитячому режимі, зареєстрований із цією адресою) у таблиці клубу на власному сайті клубу: ім'я гравця, "
               "рейтинги, кількість партій, перемог, нічиїх і поразок за останні 30 днів. E-mail, листування та інші "
               "особисті дані не показуються.\n\nЩоб дозволити, відкрийте посилання:\n{link}\n\nПосилання діє {days} "
               "днів і лише один раз. Якщо не дозволяєте, просто проігноруйте лист: дитина лишиться в клубі, але не в "
               "цій таблиці. Відкликати згоду можна будь-коли: попросіть тренера."),
    },
    "guardian_code": {
        "en": ("A new guardian code for {username} on regence",
               "Hello!\n\nSomeone asked for a new guardian code for {username}, an account in kid mode. The guardian "
               "code is what turns kid mode off and changes the account's e-mail.\n\nTo set a new code, open the "
               "link:\n{link}\n\nThe link works for {hours} h and only once. If you did not ask for it, ignore this "
               "letter: the old code stays."),
        "uk": ("Новий код опікуна для {username} на regence",
               "Вітаємо!\n\nХтось попросив новий код опікуна для {username} — акаунта в дитячому режимі. Код опікуна "
               "вимикає дитячий режим і змінює e-mail акаунта.\n\nЩоб задати новий код, відкрийте посилання:\n{link}"
               "\n\nПосилання діє {hours} год і лише один раз. Якщо ви цього не просили, проігноруйте лист: старий "
               "код лишиться."),
    },
}


def render(kind: Kind, language: str, **params: str | int) -> tuple[str, str]:
    """The e-mail subject and body in the player's language, both with the parameters; other languages -- English."""
    lang: Language = next((code for code in LANGUAGES if code == language), "en")
    subject, body = TEMPLATES[kind][lang]
    return subject.format(**params), body.format(**params)


def _send_smtp(message: EmailMessage) -> None:
    """Blocking send (we wait for the server no more than 20 s): called by ``deliver``."""
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as smtp:
        if settings.SMTP_STARTTLS:
            smtp.starttls()
        if settings.SMTP_USER:
            smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        smtp.send_message(message)


# Retries of a temporary failure: the first after MAIL_RETRY_BASE_S, then doubling up to MAIL_RETRY_MAX_S; at most
# MAIL_MAX_RETRIES (about two and a half hours in all) - a reset link lives longer than that only for the guardian letter.
MAIL_MAX_RETRIES = 8
MAIL_RETRY_BASE_S = 60
MAIL_RETRY_MAX_S = 3600
# SMTP answers from this code up are permanent (RFC 5321: 5yz): retrying them only annoys the provider.
PERMANENT_SMTP_CODE = 500


def _message(to: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = settings.MAIL_FROM
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    return message


# Marks a sealed body in the broker message, so a letter queued unsealed by the previous release is still delivered as is.
SEALED_BODY_PREFIX = "sealed:v1:"


def seal_queued_body(body: str) -> str:
    """The body as it goes into the broker (task 39.24): encrypted, so the one-time link is not on the Redis disk."""
    from src.core import secret_box

    return SEALED_BODY_PREFIX + secret_box.seal(body)


def open_queued_body(queued: str) -> str | None:
    """
    The body for delivery: opens a sealed one; an unsealed one (queued by the previous release) comes back as is. None -
    it cannot be opened (SECRET_KEY rotated while the letter waited; secret_box logs it): the letter is dropped.
    """
    if not queued.startswith(SEALED_BODY_PREFIX):
        return queued
    from src.core import secret_box

    return secret_box.open_sealed(queued.removeprefix(SEALED_BODY_PREFIX), owner="a queued letter",
                                  consequence="the letter is dropped; the player asks for a new link")


def is_permanent(exc: BaseException) -> bool:
    """Whether a delivery failure is final: a 5xx answer for the recipient or the message (not a network error)."""
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return all(code >= PERMANENT_SMTP_CODE for code, _ in exc.recipients.values())
    if isinstance(exc, smtplib.SMTPResponseException):
        return exc.smtp_code >= PERMANENT_SMTP_CODE
    return False


def retry_delay_s(attempt: int) -> int:
    """The pause before retry number attempt (0-based): MAIL_RETRY_BASE_S doubling, capped at MAIL_RETRY_MAX_S."""
    return min(MAIL_RETRY_BASE_S << attempt, MAIL_RETRY_MAX_S)


def deliver(to: str, subject: str, body: str) -> None:
    """
    Blocking delivery by SMTP (the Celery worker, or a thread when the broker is down). Raises the SMTP or network
    error; the caller decides between a retry and giving up (is_permanent).
    """
    _send_smtp(_message(to, subject, body))


async def _suppressed(to: str) -> bool:
    """
    Whether the provider reported this address as permanently undeliverable or complaining (task 41.1,
    src/services/mail_suppression.py) - a short session of its own, so callers need no database. If the check itself
    fails the letter still goes: a reset link that does not arrive is worse than one more bounce.
    """
    from src.services import mail_suppression

    try:
        async with AsyncSessionLocal() as db:
            return await mail_suppression.is_suppressed(db, to)
    except SoftTimeLimitExceeded:
        raise  # a Celery task's time is up (task 39.98): not this step's failure to carry on past
    except Exception:  # noqa: BLE001 - logged; the letter is sent unchecked rather than lost
        logger.exception("mail suppression check failed; sending unchecked")
        return False


async def send(to: str, subject: str, body: str) -> None:
    """
    An e-mail: queued for the worker with retries (task 41.1); without SMTP_HOST -- to the log. With the broker down it is
    delivered directly once. A failure is logged and never shown to the requester.
    """
    if not settings.SMTP_HOST:
        logger.info("mail (SMTP_HOST is empty, not sent) to=%s subject=%s\n%s", to, subject, body)
        return
    if await _suppressed(to):
        logger.warning("mail_not_sent_suppressed", extra={"subject": subject})  # the address is never logged
        return
    from src.services import task_dispatch

    if await task_dispatch.schedule_mail(to, subject, body):
        return
    try:
        await run_network(deliver, to, subject, body)   # the network pool (task 43.9)
    except (OSError, smtplib.SMTPException):
        logger.exception("mail to %s failed (sent directly: the queue is unavailable)", to)
