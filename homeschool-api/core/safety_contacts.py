"""Who Bede may write to when a child says something worrying, and what the
child calls each of them.

Kept only here, on the family's own computer, encrypted. It is never sent to
Agnus Dei, the license server or a cloud database (owner ruling,
docs/DECISIONS.md): Agnus Dei does not keep a family's safety contacts.

Set in Parent Setup. The same values in `.env` (PARENT_EMAIL and the ones
beside it) are used for anything not set there.
"""
from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass

from core.config import settings

log = logging.getLogger(__name__)

_ROW_KEY = "safety_contacts"
MAX_CHARS = 200
_EMAIL = re.compile(r"[^\s@,;<>\"]+@[^\s@,;<>\"]+\.[^\s@,;<>\"]+")


@dataclass(frozen=True)
class SafetyContacts:
    first_email: str = ""
    first_called: str = ""
    second_email: str = ""
    second_called: str = ""


class InvalidContacts(ValueError):
    """The message is shown to the parent; it names no address."""


def _aad() -> bytes:
    from core.encryption import aad_for

    return aad_for("encryption_config", "value", _ROW_KEY)


def names(called: str) -> list[str]:
    return [n.strip() for n in called.split(",") if n.strip()]


def checked(contacts: SafetyContacts) -> SafetyContacts:
    clean = SafetyContacts(**{k: " ".join(str(v).split())[:MAX_CHARS] for k, v in asdict(contacts).items()})
    for email in (clean.first_email, clean.second_email):
        if email and not _EMAIL.fullmatch(email):
            raise InvalidContacts("One of the email addresses does not look right.")
    if clean.second_email and clean.second_email.lower() == clean.first_email.lower():
        raise InvalidContacts("The two parents need different email addresses.")
    if clean.second_email and not (names(clean.first_called) and names(clean.second_called)):
        raise InvalidContacts("Please fill in what your child calls each of you.")
    if {n.lower() for n in names(clean.first_called)} & {n.lower() for n in names(clean.second_called)}:
        raise InvalidContacts("The same name is listed for both parents.")
    return clean


def from_settings() -> SafetyContacts:
    return SafetyContacts(settings.parent_email, settings.parent_called,
                          settings.second_parent_email, settings.second_parent_called)


async def get(db) -> SafetyContacts:
    from core.database import EncryptionConfig
    from core.encryption import decrypt_json

    row = await db.get(EncryptionConfig, _ROW_KEY)
    if row is None:
        return from_settings()
    return SafetyContacts(**decrypt_json(row.value, _aad()))


async def load() -> SafetyContacts:
    """For an alert, which must still go out when the database does not answer."""
    from core.database import AsyncSessionLocal

    try:
        async with AsyncSessionLocal() as db:
            return await get(db)
    except Exception as exc:
        log.warning("Safety contacts could not be read (%s); using the settings file", type(exc).__name__)
        return from_settings()


async def save(db, contacts: SafetyContacts) -> SafetyContacts:
    from core.database import EncryptionConfig
    from core.encryption import encrypt_json

    contacts = checked(contacts)
    row = await db.get(EncryptionConfig, _ROW_KEY)
    if contacts == SafetyContacts():
        if row is not None:
            await db.delete(row)
    else:
        blob = encrypt_json(asdict(contacts), _aad())
        if row is None:
            db.add(EncryptionConfig(key=_ROW_KEY, value=blob))
        else:
            row.value = blob
    await db.commit()
    return await get(db)


async def tell_removed(before: SafetyContacts, after: SafetyContacts) -> None:
    """An address taken off the list is told so, because either parent can
    change it and the one removed may be the one a child needs."""
    from services.email_service import send_email

    kept = {after.first_email.lower(), after.second_email.lower()}
    for email in (before.first_email, before.second_email):
        if email and email.lower() not in kept:
            await send_email(email, subject="You are no longer a Bede safety contact", html_body=(
                "<p>Someone signed in to your family's Bede removed this address from its safety contacts, so "
                "Bede will no longer write to you if your child says something worrying. If you did not "
                "expect this, please check Parent Setup.</p>"))
