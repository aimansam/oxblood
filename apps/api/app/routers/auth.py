"""Signing in, passwords and accounts.

  * ``POST /auth/login`` and ``POST /auth/change-password`` answer with a sign-in token. It stops
    working when the account is disabled, deleted, or gets another name, role or password
    (:func:`app.core.auth.check_account`), and otherwise after ``OXBLOOD_LOGIN_TOKEN_TTL_S``
    (8 hours).
  * ``GET/POST/PATCH/DELETE /auth/users`` manage the accounts, for admins only. Every change is
    recorded in ``audit_log``.
  * ``POST /auth/setup`` creates the very first admin.

There is no e-mail, so nobody can reset a forgotten password alone: an operator gives a new one,
shown once (``POST /api/v2/players/{id}/password``).

A failed sign-in always gives the same 401, whatever was wrong, so nobody can find out which names
exist. After 5 failures in 15 minutes a name has to wait. Passwords are never logged or returned.
"""

from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func as sql_func
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, current_token, require_role, sign_token
from app.core.config import settings
from app.db import models as db_models
from app.db.models import AuditAction, AuditLog
from app.db.models_drill import Drill, DrillParticipant, DrillStatus
from app.db.session import get_session
from app.services import memory_store
from app.services.account_cleanup import delete_account
from app.services.users import (
    MIN_PASSWORD,
    DuplicateSubError,
    UserNotFoundError,
    UserStoreError,
    authenticate,
    check_password,
    check_username,
    count_active_admins,
    create_user,
    get_by_sub,
    list_users,
    set_password,
    touch_last_login,
    update_user,
)

router = APIRouter()


# --- rate-limit config (separate bucket from drill-start) -------------------


# 5 failed attempts per sub per 15 min. Why a separate config:
# login is auth, drill-start is resource — different blast radii.
_LOGIN_LIMIT: int = 5
_LOGIN_WINDOW_SECONDS: int = 15 * 60


def _login_bucket_key(sub: str) -> str:
    return f"auth:{sub}"


async def _read_login_count(sub: str) -> int:
    """The number of failed attempts recorded for ``sub`` in the current window."""
    return memory_store.counters.get(_login_bucket_key(sub))


async def _check_login_limit_no_increment(sub: str) -> None:
    """Raise 429 if ``sub`` has already exceeded the budget.

    Read-only — does NOT increment. Used on every login attempt
    (success or failure) so the budget reflects only prior
    failures, not legitimate logins.
    """
    count = await _read_login_count(sub)
    if count >= _LOGIN_LIMIT:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"too many failed login attempts for {sub!r}: "
                f"{count}/{_LOGIN_LIMIT} in the last "
                f"{_LOGIN_WINDOW_SECONDS // 60}m; try again later"
            ),
        )


async def _increment_login_limit(sub: str) -> None:
    """Record a failed auth. The window refreshes on every failure, so a flood keeps the budget full."""
    memory_store.counters.incr(_login_bucket_key(sub), _LOGIN_WINDOW_SECONDS)


def forget_failed_logins(sub: str) -> None:
    """A new password was handed out: the attempts with the forgotten one no longer count."""
    memory_store.counters.forget(_login_bucket_key(sub))


# --- token TTL --------------------------------------------------------------


def _login_token_ttl_s() -> int:
    """Default 8h. Overridable via ``OXBLOOD_LOGIN_TOKEN_TTL_S``."""
    raw = getattr(settings, "login_token_ttl_s", None)
    if raw is None:
        return 8 * 3600
    try:
        v = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 8 * 3600
    return v if v > 0 else 8 * 3600


# --- request/response shapes ----------------------------------------------


class LoginRequest(BaseModel):
    sub: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=512)


class LoginResponse(BaseModel):
    token: str
    sub: str
    role: str
    iat: int
    exp: int
    ttl_remaining_s: int
    # True when the password was generated for the user: the token is then limited to changing it.
    must_change_password: bool = False


def _signed_in(user: db_models.User, *, role: str | None = None, ttl: int = 0) -> LoginResponse:
    """A token for this account as it is now: a later change to it makes the token useless."""
    role, ttl = role or user.role, ttl or _login_token_ttl_s()
    now = int(time.time())
    return LoginResponse(
        token=sign_token(user.sub, role, ttl, uid=user.id, ver=user.token_version),
        sub=user.sub,
        role=role,
        iat=now,
        exp=now + ttl,
        ttl_remaining_s=ttl,
        must_change_password=role == CHANGE_PASSWORD_ROLE,
    )


class UserPublic(BaseModel):
    """User row safe to return from the admin endpoint.

    No password hash. ``id`` is included because drill participant
    assignment uses the numeric auth user id as its foreign key.
    ``last_login_at`` is operational telemetry; everything else is
    what the admin needs to manage accounts.
    """

    id: int
    sub: str
    role: str
    disabled: bool
    last_login_at: str | None
    created_at: str
    # Set for an account that was made for one exercise and is deleted when that is cleaned up.
    temporary_for: str | None = None


# --- endpoints ---------------------------------------------------------------


@router.get(
    "/setup",
    summary="Probe whether first-admin setup is needed (public)",
    status_code=status.HTTP_200_OK,
)
async def setup_probe(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, bool]:
    """Return ``{"needs_setup": true}`` when no users exist yet, otherwise
    ``{"needs_setup": false}``.

    This endpoint is intentionally public (no token required). It lets the
    portal decide on first paint whether to show the sign-in form (returning
    deployment) or the onboarding wizard (empty deployment).

    The only information leaked is "has any user ever been created?" — the
    same binary fact a caller learns from getting a 409 on
    ``POST /auth/setup``. No enumeration risk.
    """
    count: int = (
        await session.execute(select(sql_func.count()).select_from(db_models.User))
    ).scalar_one()
    return {"needs_setup": count == 0}


@router.post(
    "/login",
    summary="Credential login — username + password → HMAC token",
)
async def login(
    body: LoginRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> LoginResponse:
    """Mint an HMAC token after verifying the password.

    Failure modes are deliberately collapsed into a single
    ``HTTP 401`` with the same message so a caller can't tell
    whether the ``sub`` exists, the password was wrong, or the
    account is disabled. Rate-limited via the per-sub bucket
    above (5 failed attempts / 15 min).
    """
    sub = body.sub.strip()
    # Check the rate-limit BEFORE the DB query. The check itself
    # does not increment the bucket — only a failed auth does
    # (see below). An attacker who floods with bogus subs does
    # not accumulate budget; each failed-auth call does.
    await _check_login_limit_no_increment(sub)

    user = await authenticate(session, sub=sub, password=body.password)
    if user is None:
        # Failed auth: increment the bucket so a flood of wrong
        # passwords eventually trips 429.
        await _increment_login_limit(sub)
        # Generic message — no enumeration.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Best-effort last_login_at update. A DB blip shouldn't log
    # the user out, so we swallow errors here.
    try:
        await touch_last_login(session, user)
        await session.commit()
    except Exception:  # noqa: BLE001 — best-effort
        await session.rollback()

    if user.must_change_password:
        # A role that no endpoint accepts: the only thing this token can do is change the password.
        return _signed_in(user, role=CHANGE_PASSWORD_ROLE, ttl=_CHANGE_PASSWORD_TTL_S)
    return _signed_in(user)


# Token role while a generated password is still in force. It matches no ``Role``, so every
# role-gated endpoint answers 403 and every enrolment check fails.
CHANGE_PASSWORD_ROLE = "password_change"
_CHANGE_PASSWORD_TTL_S = 15 * 60


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=512)
    new_password: str = Field(min_length=MIN_PASSWORD, max_length=512)


@router.post(
    "/change-password",
    summary="Change your own password (required at first sign-in for generated passwords)",
)
async def change_password(
    body: ChangePasswordRequest,
    token: Annotated[TokenData, Depends(current_token)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> LoginResponse:
    """Verify the current password, set the new one, and return a normal token for the account."""
    if token is None:
        raise HTTPException(status_code=401, detail="authentication required")
    sub = token.sub
    await _check_login_limit_no_increment(sub)
    user = await authenticate(session, sub=sub, password=body.current_password)
    if user is None:
        await _increment_login_limit(sub)
        # 400, not 401: the client treats a 401 as an expired session and signs the user out.
        raise HTTPException(status_code=400, detail="the current password is not correct")
    if body.new_password == body.current_password:
        raise HTTPException(
            status_code=422, detail="Choose a password different from the current one."
        )
    _check_new(user.sub, body.new_password)
    await set_password(session, user=user, new_password=body.new_password)
    user.must_change_password = False
    await session.commit()
    return _signed_in(user)


@router.post(
    "/logout",
    summary="Logout (stateless best-effort)",
)
async def logout() -> dict[str, bool]:
    """Stateless logout — the client drops the token.

    No server-side state to clear. Returning ``{"ok": True}`` so
    the portal can chain a state-update.
    """
    return {"ok": True}


@router.get(
    "/users",
    summary="List users (admin only)",
    dependencies=[Depends(require_role(Role.ADMIN))],
)
async def list_users_endpoint(
    session: Annotated[AsyncSession, Depends(get_session)],
    _token=Depends(current_token),
) -> list[UserPublic]:
    """All user rows, newest first. Password hash is never returned."""
    titles = await session.execute(
        select(Drill.id, Drill.title).where(
            Drill.id.in_(select(db_models.User.created_for_drill_id))
        )
    )
    exercises = {drill_id: title for drill_id, title in titles}
    rows = await list_users(session)
    return [
        _public_user(
            u,
            temporary_for=exercises.get(u.created_for_drill_id, "an exercise that is gone")
            if u.created_for_drill_id
            else None,
        )
        for u in rows
    ]


def _public_user(user: db_models.User, temporary_for: str | None = None) -> UserPublic:
    return UserPublic(
        id=user.id,
        sub=user.sub,
        role=user.role,
        disabled=user.disabled,
        last_login_at=user.last_login_at.isoformat() if user.last_login_at else None,
        created_at=user.created_at.isoformat(),
        temporary_for=temporary_for,
    )


def _check_new(name: str | None, password: str | None, username: str = "") -> None:
    """The rules for a name or password that somebody chose. 422 says what to change."""
    try:
        if name is not None:
            check_username(name.strip())
        if password is not None:
            check_password(password, username or (name or "").strip())
    except UserStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _record(session: AsyncSession, action: AuditAction, actor: str, target: str, **what) -> None:
    session.add(AuditLog(action=action, actor=actor, details={"target_sub": target, **what}))


# --- F10: first-admin bootstrap + admin user creation -------------------


class SetupRequest(BaseModel):
    """Body for ``POST /auth/setup``.

    Used by the in-portal onboarding wizard (F10.3) to create
    the very first admin without requiring the operator to set
    ``OXBLOOD_BOOTSTRAP_ADMIN_*`` env vars + restart the API.

    Public endpoint; only the first call succeeds. Once any
    user exists, the wizard falls through to the sign-in flow.
    """

    sub: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=512)


@router.post(
    "/setup",
    summary="F10: bootstrap the very first admin (public, single-shot)",
    status_code=status.HTTP_201_CREATED,
)
async def setup_first_admin(
    body: SetupRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> LoginResponse:
    """Create the first admin if (and only if) no users exist yet.

    Status codes:
      * 201 -- first admin created; returns the login response
                so the wizard can stash the token + redirect.
      * 409 -- at least one user already exists. The wizard
                treats this as "step 1 already complete" and
                advances to step 2.

    Why the endpoint is public:
      The first admin can't have a token yet (no token = no
      admin = can't create the admin). So the only way to break
      the chicken-and-egg cycle is a public endpoint that's
      gated by the "no users yet" invariant.

    Why the single-shot guard matters:
      Once the admin is created, the endpoint must reject
      further calls so a leaked setup URL can't grow the user
      table. We check the user count under a SELECT and race-
      tolerate by re-checking after insert.

    The same rules for names and passwords apply as for every other account.
    """
    # Single-shot gate: 409 if any user already exists.
    n = (await session.execute(select(sql_func.count(db_models.User.id)))).scalar_one()
    if n and n > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=("setup is single-shot: at least one user already exists; sign in instead"),
        )

    _check_new(body.sub, body.password)
    try:
        user = await create_user(
            session, sub=body.sub, password=body.password, role=Role.ADMIN.value
        )
        _record(session, AuditAction.USER_CREATED, user.sub, user.sub, role=user.role)
        await session.commit()
    except DuplicateSubError:
        # Lost a race with another setup call.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"There is already an account called {body.sub}.",
        )
    except UserStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )

    return _signed_in(user)


class CreateUserRequest(BaseModel):
    """Body for ``POST /auth/users`` (F10.2).

    Admin-only. Used by the wizard's "form team" step to create
    red-team / blue-team players in bulk before launching the
    exercise.
    """

    sub: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=512)
    role: str = Field(min_length=1, max_length=32)


@router.post(
    "/users",
    summary="F10.2: admin creates a user (red/blue/leader/etc.)",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_role(Role.ADMIN))],
)
async def create_user_endpoint(
    body: CreateUserRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    token: Annotated[TokenData, Depends(current_token)],
) -> UserPublic:
    """Insert a new user.

    Status codes:
      * 201 -- user created; returns the public row.
      * 409 -- the name is taken, in any mix of capitals.
      * 422 -- the name, password or role is not allowed; ``detail`` says why.

    Nobody can sign up alone: OxBlood is a closed range, and an admin adds the people who use it.
    """
    _check_new(body.sub, body.password)
    try:
        user = await create_user(session, sub=body.sub, password=body.password, role=body.role)
        _record(session, AuditAction.USER_CREATED, token.sub, user.sub, role=user.role)
        await session.commit()
    except DuplicateSubError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except UserStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    return _public_user(user)


class UpdateUserRequest(BaseModel):
    """Body for ``PATCH /auth/users/{sub}`` (admin only)."""

    new_sub: str | None = Field(default=None, min_length=1, max_length=64)
    role: str | None = Field(default=None, min_length=1, max_length=32)
    password: str | None = Field(default=None, min_length=1, max_length=512)
    disabled: bool | None = None


async def _account_or_404(session: AsyncSession, sub: str) -> db_models.User:
    user = await get_by_sub(session, sub)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"There is no account called {sub}."
        )
    return user


async def _open_exercise(
    session: AsyncSession, user_id: int, statuses: set[DrillStatus]
) -> tuple[str, str] | None:
    """Title and side of an exercise in one of these states that this account plays in."""
    row = (
        await session.execute(
            select(Drill.title, DrillParticipant.role)
            .join(Drill, Drill.id == DrillParticipant.drill_id)
            .where(
                DrillParticipant.user_id == user_id,
                DrillParticipant.status.not_in(["removed", "left"]),
                Drill.deleted_at.is_(None),
                Drill.status.in_(statuses),
            )
            .order_by(Drill.id.desc())
            .limit(1)
        )
    ).first()
    return (row[0], row[1]) if row else None


# ``:path`` because older accounts can have a slash in their name.
@router.patch(
    "/users/{sub:path}",
    summary="Admin: edit a user's username, role, password, or disabled flag",
    dependencies=[Depends(require_role(Role.ADMIN))],
)
async def update_user_endpoint(
    sub: str,
    body: UpdateUserRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    token: Annotated[TokenData, Depends(current_token)],
) -> UserPublic:
    """Edit an existing user. Any change signs them out.

    Refused with 409: demoting or disabling the last active admin, disabling yourself, a name that is
    taken, and another role for somebody who is on the roster of an exercise that is not over (they
    would keep the old side there).
    """
    current = await _account_or_404(session, sub)
    before = (current.sub, current.role, current.disabled)
    new_name = body.new_sub.strip() if body.new_sub is not None else None
    _check_new(
        new_name if new_name != current.sub else None, body.password, new_name or current.sub
    )
    if body.disabled is True and token.sub == current.sub:
        raise HTTPException(status_code=409, detail="You cannot disable your own account.")
    loses_admin = (
        current.role == Role.ADMIN.value
        and not current.disabled
        and ((body.role is not None and body.role != Role.ADMIN.value) or body.disabled is True)
    )
    if loses_admin and await count_active_admins(session) <= 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This is the last admin who can sign in. Make somebody else an admin first.",
        )
    if body.role is not None and body.role != current.role:
        playing = await _open_exercise(
            session, current.id, {DrillStatus.SCHEDULED, DrillStatus.ACTIVE, DrillStatus.PAUSED}
        )
        if playing:
            title, side = playing
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"{current.sub} plays {side.title()} in “{title}”. Take them off that "
                "exercise first, or wait until it is over.",
            )
    try:
        user = await update_user(
            session,
            sub=sub,
            new_sub=new_name,
            role=body.role,
            password=body.password,
            disabled=body.disabled,
        )
    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"There is no account called {sub}."
        ) from exc
    except DuplicateSubError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except UserStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    changed: dict[str, object] = {}
    if user.sub != before[0]:
        changed["name"] = [before[0], user.sub]
    if user.role != before[1]:
        changed["role"] = [before[1], user.role]
    if body.password is not None:
        changed["password"] = True
    if changed:
        _record(session, AuditAction.USER_CHANGED, token.sub, user.sub, **changed)
    if user.disabled != before[2]:
        action = AuditAction.USER_DISABLED if user.disabled else AuditAction.USER_ENABLED
        _record(session, action, token.sub, user.sub)
    await session.commit()
    return _public_user(user)


@router.delete(
    "/users/{sub:path}",
    summary="Admin: delete a user",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_role(Role.ADMIN))],
)
async def delete_user_endpoint(
    sub: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    token: Annotated[TokenData, Depends(current_token)],
) -> None:
    """Delete an existing user. Their results stay in the exercises they played.

    Refused with 409: yourself, the last active admin, and somebody who is playing right now.
    """
    current = await _account_or_404(session, sub)
    if token.sub == current.sub:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="You cannot delete your own account."
        )
    if current.role == Role.ADMIN.value and not current.disabled:
        if await count_active_admins(session) <= 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This is the last admin who can sign in. Make somebody else an admin first.",
            )
    playing = await _open_exercise(session, current.id, {DrillStatus.ACTIVE, DrillStatus.PAUSED})
    if playing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"{current.sub} is playing in “{playing[0]}”. Wait until it is over, "
            "or disable the account.",
        )
    _record(session, AuditAction.USER_DELETED, token.sub, current.sub, role=current.role)
    await delete_account(session, current)
    await session.commit()
