"""登录、登出与当前用户。会话令牌只放在 HttpOnly Cookie。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from courseqa.api.deps import CurrentUser, DbSession, SettingsDep, require_csrf
from courseqa.api.schemas import LoginRequest
from courseqa.api.serializers import user_payload
from courseqa.domains.audit import service as audit
from courseqa.domains.auth import security
from courseqa.domains.auth.service import (
    authenticate,
    clear_login_failures,
    is_login_locked,
    new_session,
    note_login_failure,
    revoke_session,
)
from courseqa.errors import (
    INVALID_CREDENTIALS,
    LOGIN_LOCKED,
    ORIGIN_INVALID,
    err,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _check_origin(request: Request, settings) -> None:
    origin = request.headers.get("origin")
    if origin is not None and origin not in settings.allowed_origin_list:
        raise err(*ORIGIN_INVALID)


async def _set_cookie(
    response: Response, *, token: str, settings, db: AsyncSession
) -> None:
    _ = db
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.post("/login")
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: SettingsDep,
) -> dict:
    _check_origin(request, settings)
    client = _client(request)
    if is_login_locked(payload.username, client, settings):
        raise err(*LOGIN_LOCKED)
    user = await authenticate(db, payload.username, payload.password)
    if user is None:
        note_login_failure(payload.username, client)
        audit.record(
            db,
            action="login_failed",
            request_id=getattr(request.state, "request_id", None),
            detail={"reason": "invalid_credentials"},
        )
        await db.commit()
        raise err(*INVALID_CREDENTIALS)
    clear_login_failures(payload.username, client)
    session, token, csrf_token = new_session(db, user, settings)
    audit.record(
        db,
        action="login_succeeded",
        user_id=user.id,
        object_type="auth_session",
        object_id=session.id,
        request_id=getattr(request.state, "request_id", None),
    )
    await db.commit()
    await _set_cookie(response, token=token, settings=settings, db=db)
    return {"user": user_payload(user), "csrf_token": csrf_token}


@router.post("/logout", dependencies=[Depends(require_csrf)])
async def logout(
    response: Response,
    ctx: CurrentUser,
    db: DbSession,
    settings: SettingsDep,
    request: Request,
) -> dict:
    await revoke_session(db, ctx.auth_session)
    audit.record(
        db,
        action="logout",
        user_id=ctx.user_id,
        object_type="auth_session",
        object_id=ctx.auth_session.id,
        request_id=getattr(request.state, "request_id", None),
    )
    await db.commit()
    response.delete_cookie(settings.cookie_name, path="/")
    return {"status": "logged_out"}


@router.get("/me")
async def me(ctx: CurrentUser, db: DbSession) -> dict:
    csrf_token = security.new_csrf_token()
    ctx.auth_session.csrf_hash = security.sha256_hex(csrf_token)
    await db.commit()
    return {"user": user_payload(ctx.user), "csrf_token": csrf_token}
