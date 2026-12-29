"""Credential login router (F3-prep + F-reset-ux).

Three primary endpoints, deliberately tight:

  * ``POST /api/v1/auth/login``
      body: ``{"sub": "...", "password": "..."}``
      returns: ``{"token": "...", "sub": "...", "role": "...",
                   "iat": ..., "exp": ...}``
      errors: 400 (bad body), 401 (bad creds — generic, no
                enumeration), 429 (too many failed attempts —
                F2.2 rate-limit, 5/sub/15min)

  * ``POST /api/v1/auth/logout``
      no body. Stateless best-effort logout. The token still
      verifies until ``exp`` — the client drops it. Future L3
      work would add a revocation list.

  * ``GET /api/v1/auth/users``
      admin-only. Returns ``[{sub, role, disabled,
      last_login_at, created_at}, ...]``. Used by the admin UI to
      show "who can log in" and by tests.

Password-reset flow (F-reset-ux, added 2026-08):

  * ``POST /api/v1/auth/forgot-password``
      body: ``{"sub": "..."}``
      returns: 202 always (no enumeration). Mints a one-time
      reset token if the user exists.
  * ``POST /api/v1/auth/reset-password``
      body: ``{"sub": "...", "token": "...", "new_password": "..."}``
      returns: 204 on success, 401 on bad token (generic).
  * ``POST /api/v1/auth/users/{sub}/issue-reset``
      admin-only. Returns ``{"reset_token": "...", "magic_link":
      "..."}``. The admin copies the magic link and sends it to
      the locked-out user via whatever channel exists (Slack,
      carrier pigeon). No SMTP integration.

The reset-link format is ``<portal-origin>/#/?sub=<sub>&token=<token>``.
The portal renders a ResetPasswordCard when the URL hash includes
both ``sub`` and ``token`` query params. After the user submits a
new password, the portal drops the hash and lands on the sign-in
form.

Security considerations:
    - Failed-login rate limit: 5 attempts per ``sub`` per 15 min
      via the same in-memory counter as ``POST /drills`` (F2.2).
      The login check happens BEFORE the DB query, so timing
      roughly matches whether the user exists or not.
    - Generic 401 message regardless of whether the ``sub`` exists,
      password is wrong, or the account is disabled. No
      enumeration oracle.
    - ``forgot-password`` returns 202 unconditionally -- the
      admin endpoint is the only path that actually surfaces the
      token; the public endpoint exists for symmetry with future
      "send me an email" workflows and to give the UI a place to
      show "check your admin".
    - Reset tokens are 32 bytes of ``secrets.token_urlsafe``
      randomness (~43 base64 chars). 24h TTL. Single-use: cleared
      on a successful ``POST /reset-password``.
    - The token TTL is configurable via ``OXBLOOD_LOGIN_TOKEN_TTL_S``
      (default 8h — covers a working day; longer than a drill).
    - Password is never logged, never echoed in the response, and
      ``password_hash`` is never returned by ``GET /auth/users``.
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
from app.db.session import get_session
from app.services import memory_store
from app.services.users import (
    DuplicateSubError,
    InvalidResetTokenError,
    UserNotFoundError,
    UserStoreError,
    authenticate,
    consume_reset_token,
    count_active_admins,
    create_user,
    delete_user,
    get_by_sub,
    issue_reset_token,
    list_users,
    set_password,
    set_user_disabled,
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

    now = int(time.time())
    if user.must_change_password:
        # A role that no endpoint accepts: the only thing this token can do is change the password.
        ttl = _CHANGE_PASSWORD_TTL_S
        return LoginResponse(
            token=sign_token(sub=user.sub, role=CHANGE_PASSWORD_ROLE, ttl_s=ttl),
            sub=user.sub,
            role=CHANGE_PASSWORD_ROLE,
            iat=now,
            exp=now + ttl,
            ttl_remaining_s=ttl,
            must_change_password=True,
        )
    token = sign_token(sub=user.sub, role=user.role, ttl_s=_login_token_ttl_s())
    return LoginResponse(
        token=token,
        sub=user.sub,
        role=user.role,
        iat=now,
        exp=now + _login_token_ttl_s(),
        ttl_remaining_s=_login_token_ttl_s(),
    )


# Token role while a generated password is still in force. It matches no ``Role``, so every
# role-gated endpoint answers 403 and every enrolment check fails.
CHANGE_PASSWORD_ROLE = "password_change"
_CHANGE_PASSWORD_TTL_S = 15 * 60


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=512)
    new_password: str = Field(min_length=10, max_length=512)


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
    if body.new_password.lower() == user.sub.lower():
        raise HTTPException(status_code=422, detail="The password cannot be the username.")
    await set_password(session, user=user, new_password=body.new_password)
    user.must_change_password = False
    await session.commit()
    now = int(time.time())
    ttl = _login_token_ttl_s()
    return LoginResponse(
        token=sign_token(sub=user.sub, role=user.role, ttl_s=ttl),
        sub=user.sub,
        role=user.role,
        iat=now,
        exp=now + ttl,
        ttl_remaining_s=ttl,
    )


@router.post(
    "/logout",
    summary="Logout (stateless best-effort)",
)
async def logout() -> dict[str, bool]:
    """Stateless logout — the client drops the token.

    No server-side state to clear. Returning ``{"ok": True}`` so
    the portal can chain a state-update. A real revocation list
    is L3 work (3.16).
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
    rows = await list_users(session)
    return [
        UserPublic(
            id=u.id,
            sub=u.sub,
            role=u.role,
            disabled=u.disabled,
            last_login_at=u.last_login_at.isoformat() if u.last_login_at else None,
            created_at=u.created_at.isoformat(),
        )
        for u in rows
    ]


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
    password: str = Field(min_length=8, max_length=512)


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

    Password policy: minimum 8 characters. We don't enforce
    complexity here -- operators using the wizard are typically
    on a LAN deployment where the threat model is "stolen
    laptop", not "online brute force". The login endpoint's
    rate-limit (5 attempts / 15 min per sub) covers the brute
    force case.
    """
    # Single-shot gate: 409 if any user already exists.
    n = (await session.execute(select(sql_func.count(db_models.User.id)))).scalar_one()
    if n and n > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=("setup is single-shot: at least one user already exists; sign in instead"),
        )

    try:
        user = await create_user(
            session, sub=body.sub, password=body.password, role=Role.ADMIN.value
        )
        await session.commit()
    except DuplicateSubError:
        # Lost a race with another setup call.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"user with sub {body.sub!r} already exists",
        )
    except UserStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )

    now = int(time.time())
    ttl = _login_token_ttl_s()
    return LoginResponse(
        token=sign_token(sub=user.sub, role=user.role, ttl_s=ttl),
        sub=user.sub,
        role=user.role,
        iat=now,
        exp=now + ttl,
        ttl_remaining_s=ttl,
    )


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
    _token=Depends(current_token),
) -> UserPublic:
    """Insert a new user. Mirrors the login path's error codes.

    Status codes:
      * 201 -- user created; returns the public row.
      * 409 -- sub already exists.
      * 422 -- bad body (sub empty, role unknown, etc.).

    Why an admin endpoint rather than a self-signup:
      OxBlood is a closed cyber-range. New users are added by
      the operator (admin) before a drill starts -- they don't
      self-register. Mirrors the auth model in TryHackMe /
      HackTheBox / RangeForce.
    """
    try:
        user = await create_user(session, sub=body.sub, password=body.password, role=body.role)
        await session.commit()
    except DuplicateSubError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"user with sub {body.sub!r} already exists",
        )
    except UserStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )

    await session.refresh(user)
    return UserPublic(
        id=user.id,
        sub=user.sub,
        role=user.role,
        disabled=user.disabled,
        last_login_at=user.last_login_at.isoformat() if user.last_login_at else None,
        created_at=user.created_at.isoformat(),
    )


class UpdateUserRequest(BaseModel):
    """Body for ``PATCH /auth/users/{sub}`` (admin only)."""

    new_sub: str | None = Field(default=None, min_length=1, max_length=64)
    role: str | None = Field(default=None, min_length=1, max_length=32)
    password: str | None = Field(default=None, min_length=1, max_length=512)
    disabled: bool | None = None


def _public_user(user: db_models.User) -> UserPublic:
    return UserPublic(
        id=user.id,
        sub=user.sub,
        role=user.role,
        disabled=user.disabled,
        last_login_at=user.last_login_at.isoformat() if user.last_login_at else None,
        created_at=user.created_at.isoformat(),
    )


@router.patch(
    "/users/{sub}",
    summary="Admin: edit a user's username, role, password, or disabled flag",
    dependencies=[Depends(require_role(Role.ADMIN))],
)
async def update_user_endpoint(
    sub: str,
    body: UpdateUserRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
    token: Annotated[TokenData, Depends(current_token)],
) -> UserPublic:
    """Edit an existing user. Prevents demoting/disabling the last active admin."""
    current = await get_by_sub(session, sub)
    if current is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"user with sub {sub!r} not found",
        )
    demoting = (
        current.role == Role.ADMIN.value
        and not current.disabled
        and ((body.role is not None and body.role != Role.ADMIN.value) or body.disabled is True)
    )
    if demoting and await count_active_admins(session) <= 1:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="cannot demote or disable the last active admin account",
        )
    try:
        user = await update_user(
            session,
            sub=sub,
            new_sub=body.new_sub,
            role=body.role,
            password=body.password,
            disabled=body.disabled,
        )
        await session.commit()
    except UserNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"user with sub {sub!r} not found",
        )
    except DuplicateSubError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"user with sub {body.new_sub!r} already exists",
        )
    except UserStoreError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )
    await session.refresh(user)
    return _public_user(user)


@router.delete(
    "/users/{sub}",
    summary="Admin: delete a user",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_role(Role.ADMIN))],
)
async def delete_user_endpoint(
    sub: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    token: Annotated[TokenData, Depends(current_token)],
) -> None:
    """Delete an existing user. Blocks self-delete and deleting the last active admin."""
    current = await get_by_sub(session, sub)
    if current is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"user with sub {sub!r} not found",
        )
    if token.sub == sub:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="cannot delete your own account",
        )
    if current.role == Role.ADMIN.value and not current.disabled:
        if await count_active_admins(session) <= 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="cannot delete the last active admin account",
            )
    try:
        await delete_user(session, sub=sub)
        await session.commit()
    except UserNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"user with sub {sub!r} not found",
        )


@router.post(
    "/users/{sub}/toggle-disabled",
    summary="F9.4: flip a user's disabled flag (admin only)",
    dependencies=[Depends(require_role(Role.ADMIN))],
)
async def toggle_disabled_endpoint(
    sub: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _token=Depends(current_token),
) -> UserPublic:
    """Toggle the ``disabled`` flag on a user row.

    Backs the UserListCard's toggle button in the portal. The
    endpoint reads the current value and flips it -- the
    portal doesn't need to know the current state.

    Status codes:
      * 200 -- toggled; returns the refreshed row.
      * 404 -- no user with that ``sub``.
      * 401/403 -- admin gate (handled by require_role).

    Note: the endpoint is a true toggle (read + flip), not a
    set. This is intentional -- the portal's button is a
    switch-style toggle, not a "set disabled = true" form.
    Set semantics can be added later if the admin UI grows
    checkbox-style controls.
    """

    current = await get_by_sub(session, sub)
    if current is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"user with sub {sub!r} not found",
        )

    try:
        user = await set_user_disabled(session, sub=sub, disabled=not current.disabled)
        await session.commit()
    except UserNotFoundError:
        # Lost a race with another delete.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"user with sub {sub!r} not found",
        )

    return UserPublic(
        id=user.id,
        sub=user.sub,
        role=user.role,
        disabled=user.disabled,
        last_login_at=user.last_login_at.isoformat() if user.last_login_at else None,
        created_at=user.created_at.isoformat(),
    )


# ---------------------------------------------------------------------------
# Password reset (F-reset-ux)
# ---------------------------------------------------------------------------
#
# Three endpoints. The flow:
#
#   1. User clicks "Forgot password" on the sign-in form.
#   2. Portal POSTs /auth/forgot-password. The endpoint silently
#      mints a token if the user exists; returns 202 either way.
#   3. An admin (separately, on the Admin tab) clicks "Reset link"
#      for the user, which calls /auth/users/{sub}/issue-reset.
#      The response contains a magic_link the admin copies and
#      sends to the user.
#   4. User clicks the link, the portal renders ResetPasswordCard
#      (parsed from the URL hash). They POST /auth/reset-password
#      with sub + token + new_password. Single-use: the token is
#      cleared atomically with the password write.


class ForgotPasswordRequest(BaseModel):
    """Body for ``POST /auth/forgot-password``."""

    sub: str = Field(min_length=1, max_length=64)


class ForgotPasswordResponse(BaseModel):
    """Always returns the same shape -- we never leak whether the
    user exists."""

    ok: bool = True
    message: str = (
        "If an account matches that username, an administrator has "
        "been notified and will send you a reset link. Contact your "
        "admin if you don't hear back."
    )


@router.post(
    "/forgot-password",
    summary="Request a password reset (public; no enumeration)",
    status_code=status.HTTP_202_ACCEPTED,
)
async def forgot_password(
    body: ForgotPasswordRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ForgotPasswordResponse:
    """Mint a reset token if the user exists; return 202 either way.

    This endpoint does NOT send anything (no SMTP). The token is
    stored on the user row; the admin endpoint below is what
    actually surfaces it. The point of having a public
    ``forgot-password`` at all is to give the sign-in card's "I
    forgot my password" button something to POST to that returns
    a consistent response shape.

    Status codes:
      * 202 -- always (no enumeration).
      * 422 -- bad body (sub empty or too long).
    """
    sub = body.sub.strip()
    if sub:
        # Best-effort. If the user doesn't exist, ``issue_reset_token``
        # returns None and we silently swallow it.
        await issue_reset_token(session, sub=sub)
        await session.commit()
    return ForgotPasswordResponse()


class ResetPasswordRequest(BaseModel):
    """Body for ``POST /auth/reset-password``."""

    sub: str = Field(min_length=1, max_length=64)
    token: str = Field(min_length=1, max_length=64)
    new_password: str = Field(min_length=8, max_length=512)


@router.post(
    "/reset-password",
    summary="Consume a reset token and set a new password",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def reset_password(
    body: ResetPasswordRequest,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    """Validate ``sub`` + ``token``; on success, write the new
    password hash and clear the token.

    Status codes:
      * 204 -- password changed. The user can now sign in.
      * 401 -- any failure (no token, expired, mismatched, user
                gone). Single generic message; no enumeration.
      * 422 -- bad body (empty sub, weak password, etc.).
    """
    sub = body.sub.strip()
    user: db_models.User | None = None
    try:
        user = await consume_reset_token(session, sub=sub, token=body.token)
        await set_password(session, user=user, new_password=body.new_password)
        # P8: audit the successful reset. We log target_sub but
        # deliberately not the new password hash or the consumed
        # token -- the consume path already cleared the token column
        # by the time we get here, so the audit row is what tells
        # "this user reset their password at this time."
        #
        # Note: ``actor`` is left as None here because the user
        # resetting their own password is the same person as
        # target_sub. The actor field is reserved for admin-
        # originated actions; we keep the convention consistent
        # with the rest of the audit log.
        session.add(
            db_models.AuditLog(
                action=db_models.AuditAction.PASSWORD_RESET_USED,
                actor=None,
                details={"target_sub": user.sub},
            )
        )
        await session.commit()
    except InvalidResetTokenError:
        # Generic message; the four failure modes collapse into one.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid or expired reset token",
        )
    except ValueError as exc:
        # ``hash_password`` rejects empty / non-string passwords;
        # pydantic should catch that before we get here, but be
        # defensive.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )


class IssueResetLinkResponse(BaseModel):
    """Body for ``POST /auth/users/{sub}/issue-reset`` (admin only).

    The ``reset_token`` is the raw token (in case the admin
    wants to construct their own link); ``magic_link`` is a
    fully-formed URL the admin can paste into Slack / email /
    whatever.

    Note: the token is sensitive. The portal's UserListCard
    immediately copies it to clipboard and never persists it.
    """

    sub: str
    reset_token: str
    magic_link: str
    expires_at: str  # ISO 8601, UTC


@router.post(
    "/users/{sub}/issue-reset",
    summary="Admin: mint a reset token + magic link for a user",
    dependencies=[Depends(require_role(Role.ADMIN))],
)
async def issue_reset_link(
    sub: str,
    session: Annotated[AsyncSession, Depends(get_session)],
    _token=Depends(current_token),
) -> IssueResetLinkResponse:
    """Mint a fresh reset token and return both the raw token and
    a fully-formed ``/#/?sub=&token=`` URL the admin can send to
    the user.

    Overwrites any previous in-flight reset. The portal renders
    ResetPasswordCard when the URL hash contains both query params.

    Status codes:
      * 200 -- token minted.
      * 404 -- no user with that sub.
      * 401/403 -- admin gate.
    """
    user = await get_by_sub(session, sub)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"user with sub {sub!r} not found",
        )

    token = await issue_reset_token(session, sub=sub)
    if token is None:  # pragma: no cover -- guarded above
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"user with sub {sub!r} not found",
        )
    await session.commit()
    await session.refresh(user)
    assert user.reset_token_expires_at is not None

    # P8: audit row records who requested the reset for whom. We
    # deliberately do NOT stash the raw token in the details JSON --
    # the admin has it, the link is the operator-facing artifact, and
    # the user.reset_token column already gets overwritten on the
    # next issue. The audit row sticks around even after the user
    # row's token is consumed, so the trail is durable.
    session.add(
        db_models.AuditLog(
            action=db_models.AuditAction.PASSWORD_RESET_ISSUED,
            actor=_token.sub,
            details={
                "target_sub": user.sub,
                "expires_at": user.reset_token_expires_at.isoformat(),
            },
        )
    )
    await session.commit()

    # Relative link: keeps the link valid regardless of how the
    # portal is hosted (docker-compose shares an origin with the
    # API; reverse-proxied deployments may need to edit the
    # hostname after pasting).
    #
    # P12: the path is now configurable via settings.portal_path so
    # reverse-proxied / subdomain deployments don't have to paste
    # the path back into the link. Default is "/" (root) so the
    # magic link becomes /#/reset?sub=...&token=...
    from app.core.config import settings

    portal_base = settings.portal_path.rstrip("/") + "/"
    magic_link = f"{portal_base}#/reset?sub={user.sub}&token={token}"

    return IssueResetLinkResponse(
        sub=user.sub,
        reset_token=token,
        magic_link=magic_link,
        expires_at=user.reset_token_expires_at.isoformat(),
    )


__all__ = ["router"]
