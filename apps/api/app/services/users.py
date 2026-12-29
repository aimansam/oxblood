"""User store + password hashing for F3-prep credential login.

Why this exists alongside ``tools/issue_token.py``:

      * The paste-your-token flow still works for SSH operators and
        emergencies (kept on purpose — admin-gated bootstrap path).
      * The portal's sign-in screen (``SignInCard``) needs a real
        username + password POST so non-SSH operators can demo
        without keeping a copy of ``tools/issue_token.py`` handy.
      * ``tools/issue_token.py`` is the developer ergonomics, this
        module is the production login flow. Both mint the same
        HMAC-SHA256 token shape; the difference is how the caller
        proves their identity to get one.

Password hashing choice: argon2id via ``argon2-cffi``. Rationale:

      * argon2id won the Password Hashing Competition (2015) and is
        the OWASP-recommended default as of the time of writing.
      * No memory-vs-CPU trade-off to tune by hand; the library's
        default parameters (``time_cost=2, memory_cost=64 MiB,
        parallelism=4``) are sane for both dev and small LAN prod.
      * bcrypt would be a defensible alternative; we picked argon2id
        because it has a clearer forward-migration story (parameter
        bump via ``PasswordHasher``'s ``check_needs_rehash``).

What this module does NOT do:

      * Issue tokens. That lives in :mod:`app.core.auth.sign_token`.
        Login flow calls it after ``authenticate`` succeeds.
      * Rate-limit failed attempts. The login router does that via
        :mod:`app.services.rate_limit` (F2.2).
      * Disable account permanently. ``User.disabled`` is the kill
        switch; this module just respects it.
      * Self-signup. Admin-only creation.
"""

from __future__ import annotations

import re
import secrets
import unicodedata
from datetime import UTC, datetime

from argon2 import PasswordHasher
from argon2.exceptions import (
    InvalidHash,
    VerifyMismatchError,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role
from app.db import models as db_models

# Singleton hasher; library is internally thread-safe.
# = argon2-cffi defaults: time_cost=2, memory_cost=64 MiB, parallelism=4,
# hash_len=32, salt_len=16, type=ID. Tuned for a dev box on a LAN.
# If a future benchmark says the LAN API is CPU-bound, bump time_cost.
_HASHER = PasswordHasher()


# --- hashing ---------------------------------------------------------------


def hash_password(password: str) -> str:
    """Return an argon2id PHC string for ``password``.

    The output includes a random salt and the chosen parameters
    (``$argon2id$v=19$m=...,t=...,p=...$salt$hash``). Two callers
    passing the same password get different strings.
    """
    if not isinstance(password, str) or not password:
        raise ValueError("password must be a non-empty string")
    return _HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Constant-time-ish check; returns False on any mismatch.

    Catches:

      * bad PHC format (caller stored a non-argon2id string)
      * wrong password
      * mismatched hash type (e.g. bcrypt string in an argon2 column)

    Returns ``True`` iff the password matches. Never raises — the
    router turns a False into 401 with a generic "invalid credentials"
    message so we don't leak which axis failed.
    """
    if not password_hash or not isinstance(password_hash, str):
        return False
    if not password or not isinstance(password, str):
        return False
    try:
        return _HASHER.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHash):
        return False


# --- store ------------------------------------------------------------------


class UserStoreError(Exception):
    """Raised by :func:`create_user` on validation failures.

    The router turns ``DuplicateSubError`` into 409; other messages
    bubble up as 400.
    """


class DuplicateSubError(UserStoreError):
    """``sub`` already exists in the table, in any mix of capitals."""


MIN_PASSWORD = 10


def check_username(name: str) -> None:
    """Raise ``UserStoreError`` for a new name that is hard to type or cannot be put in an address."""
    if not name[:1].isalnum() or not all(
        c in "._-@" or unicodedata.category(c)[0] in "LMN" for c in name
    ):
        raise UserStoreError(
            "Use letters, numbers, dots, dashes and underscores in a username, "
            "and start it with a letter or a number."
        )


def check_password(password: str, username: str) -> None:
    """Raise ``UserStoreError`` for a password that is too easy to guess."""
    if len(password) < MIN_PASSWORD:
        raise UserStoreError(f"Use at least {MIN_PASSWORD} characters for the password.")
    if password.lower() == username.lower():
        raise UserStoreError("The password cannot be the username.")


async def _check_name_is_free(session: AsyncSession, name: str, but: int | None = None) -> None:
    """ "ADMIN" beside "admin" would pass for the same person."""
    taken = await session.scalar(
        select(db_models.User.sub).where(
            func.lower(db_models.User.sub) == func.lower(name), db_models.User.id != (but or 0)
        )
    )
    if taken is not None:
        raise DuplicateSubError(f"There is already an account called {taken}.")


async def create_user(
    session: AsyncSession,
    *,
    sub: str,
    password: str,
    role: str,
) -> db_models.User:
    """Insert a new user row.

    Validation:

      * ``sub`` is trimmed; empty -> ``UserStoreError``.
      * ``password`` is non-empty (length is policy, not ours).
      * ``role`` must be a member of :class:`app.core.auth.Role`.
        Unknown role strings are rejected so a typo can't mint a
        user with ``role="admine"`` (silent privilege escalation).

    Returns the persisted :class:`User` (id, created_at populated).
    Raises :class:`DuplicateSubError` on the unique constraint.
    """
    if not sub or not isinstance(sub, str):
        raise UserStoreError("sub must be a non-empty string")
    sub = sub.strip()
    if not sub:
        raise UserStoreError("sub must be a non-empty string")
    if not password or not isinstance(password, str):
        raise UserStoreError("password must be a non-empty string")
    if not role or not isinstance(role, str):
        raise UserStoreError("role must be a non-empty string")
    valid_roles = {r.value for r in Role}
    if role not in valid_roles:
        raise UserStoreError(
            f"role {role!r} not in {sorted(valid_roles)}; "
            f"must be one of: {', '.join(sorted(valid_roles))}"
        )

    await _check_name_is_free(session, sub)
    user = db_models.User(
        sub=sub,
        password_hash=hash_password(password),
        role=role,
        disabled=False,
    )
    session.add(user)
    try:
        await session.flush()
    except Exception as exc:  # IntegrityError on duplicate sub
        await session.rollback()
        msg = str(exc).lower()
        if "uq_users_sub" in msg or "unique" in msg or "duplicate" in msg:
            raise DuplicateSubError(f"There is already an account called {sub}.") from exc
        raise
    await session.refresh(user)
    return user


async def authenticate(
    session: AsyncSession,
    *,
    sub: str,
    password: str,
) -> db_models.User | None:
    """Look up the user by ``sub`` and verify the password.

    Returns ``None`` on any failure (unknown sub, wrong password,
    disabled account). Does NOT raise — the router turns ``None``
    into a 401 with a single generic message. Returning ``None``
    on disabled too is intentional: from the outside, "disabled"
    and "unknown" must look identical so an admin can freeze a
    malicious account without confirming whether the name exists.

    The DB lookup is by primary key (sub is unique-indexed), so the
    cost is one index seek even with millions of users.
    """
    if not sub or not password:
        return None
    sub = sub.strip()
    if not sub:
        return None
    stmt = select(db_models.User).where(db_models.User.sub == sub)
    user: db_models.User | None = (await session.execute(stmt)).scalar_one_or_none()
    if user is None:
        return None
    if user.disabled:
        return None
    if not verify_password(user.password_hash, password):
        return None
    return user


async def list_users(session: AsyncSession) -> list[db_models.User]:
    """All users, newest first. Admin-only at the router."""
    stmt = select(db_models.User).order_by(db_models.User.id.desc())
    return list((await session.execute(stmt)).scalars().all())


async def get_by_sub(session: AsyncSession, sub: str) -> db_models.User | None:
    """Single user lookup. Used by bootstrap and tests."""
    stmt = select(db_models.User).where(db_models.User.sub == sub)
    return (await session.execute(stmt)).scalar_one_or_none()


async def touch_last_login(session: AsyncSession, user: db_models.User) -> None:
    """Best-effort write of ``last_login_at = now()``.

    Called by the login router after a successful auth. Failures
    are swallowed by the caller (the user is already logged in;
    failing here would log them out, which is the wrong direction).
    """
    user.last_login_at = datetime.now(UTC)
    await session.flush()


class UserNotFoundError(Exception):
    """Raised by :func:`update_user` when the sub is unknown.

    The router turns this into a 404.
    """


async def count_active_admins(session: AsyncSession) -> int:
    """Count enabled admin accounts (used to protect the last admin).

    The rows stay locked until the caller commits, so two admins cannot shut each other out at once.
    """
    stmt = (
        select(db_models.User.id)
        .where(db_models.User.role == Role.ADMIN.value, db_models.User.disabled.is_(False))
        .order_by(db_models.User.id)
        .with_for_update()
    )
    return len((await session.execute(stmt)).scalars().all())


async def update_user(
    session: AsyncSession,
    *,
    sub: str,
    new_sub: str | None = None,
    role: str | None = None,
    password: str | None = None,
    disabled: bool | None = None,
) -> db_models.User:
    """Update a user's username, role, password, and/or disabled flag.

    Validation mirrors :func:`create_user`; a rename collision raises
    :class:`DuplicateSubError` and an unknown user raises
    :class:`UserNotFoundError`. Any of these changes signs the user out. Caller commits.
    """
    user = await get_by_sub(session, sub)
    if user is None:
        raise UserNotFoundError(f"user with sub {sub!r} not found")

    before = (user.sub, user.role, user.password_hash, user.disabled)
    if new_sub is not None:
        candidate = str(new_sub).strip()
        if not candidate:
            raise UserStoreError("sub must be a non-empty string")
        if candidate != user.sub:
            await _check_name_is_free(session, candidate, but=user.id)
            user.sub = candidate
    if role is not None:
        candidate_role = str(role).strip()
        valid_roles = {r.value for r in Role}
        if candidate_role not in valid_roles:
            raise UserStoreError(
                f"role {candidate_role!r} not in {sorted(valid_roles)}; "
                f"must be one of: {', '.join(sorted(valid_roles))}"
            )
        user.role = candidate_role
    if password is not None:
        if not isinstance(password, str) or not password:
            raise UserStoreError("password must be a non-empty string")
        user.password_hash = hash_password(password)
        user.must_change_password = False
    if disabled is not None:
        user.disabled = bool(disabled)
    if (user.sub, user.role, user.password_hash, user.disabled) != before:
        user.token_version += 1

    try:
        await session.flush()
    except Exception as exc:  # IntegrityError on duplicate renamed sub
        await session.rollback()
        msg = str(exc).lower()
        if "uq_users_sub" in msg or "unique" in msg or "duplicate" in msg:
            raise DuplicateSubError(f"There is already an account called {new_sub}.") from exc
        raise
    await session.refresh(user)
    return user


# --- passwords --------------------------------------------------------------

# No 0/O, 1/l/i: these passwords are read aloud and typed from paper.
_PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
# Letters that have no accent to take off, spelled the usual way.
_LATIN = str.maketrans(
    {"ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "đ": "d", "ð": "d", "ł": "l", "þ": "th", "ı": "i"}
)


def generate_password() -> str:
    return "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(12))


def username_base(name: str) -> str:
    """A username from a person's name: "José Núñez" is jose.nunez; other alphabets stay readable."""
    plain = unicodedata.normalize("NFKD", name.lower()).translate(_LATIN)
    plain = "".join(c for c in plain if not "\u0300" <= c <= "\u036f")  # Latin accents only
    plain = unicodedata.normalize("NFC", plain)
    kept = "".join(c if unicodedata.category(c)[0] in "LMN" else "." for c in plain)
    return re.sub(r"\.+", ".", kept).strip(".")[:24].strip(".") or "player"


async def set_password(
    session: AsyncSession,
    *,
    user: db_models.User,
    new_password: str,
) -> None:
    """Replace ``user.password_hash`` with an argon2id hash of
    ``new_password``, and sign the account out everywhere.

    Validation matches :func:`create_user`: non-empty, the rest is
    on the caller. Flushes; caller commits. Raises ``ValueError``
    on bad input (matches :func:`hash_password`).
    """
    user.password_hash = hash_password(new_password)
    user.token_version += 1
    await session.flush()


__all__ = [
    "MIN_PASSWORD",
    "check_password",
    "check_username",
    "DuplicateSubError",
    "UserNotFoundError",
    "UserStoreError",
    "authenticate",
    "create_user",
    "generate_password",
    "get_by_sub",
    "hash_password",
    "list_users",
    "count_active_admins",
    "set_password",
    "touch_last_login",
    "update_user",
    "username_base",
    "verify_password",
]
