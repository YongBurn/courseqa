"""HTTP 层共享依赖：数据库会话、认证、CSRF/Origin、课程成员授权与分页。"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from courseqa.config import Settings
from courseqa.domains.auth import security
from courseqa.errors import (
    CSRF_INVALID,
    FORBIDDEN,
    NOT_AUTHENTICATED,
    NOT_FOUND,
    VALIDATION_ERROR,
    err,
)
from courseqa.infrastructure.orm import AuthSession, Course, CourseMember, MemberRole, User

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    session_factory = request.app.state.session_factory
    async with session_factory() as session:
        yield session


DbSession = Annotated[AsyncSession, Depends(get_db)]


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


class AuthContext:
    """已认证用户与其服务器端会话。"""

    def __init__(self, user: User, auth_session: AuthSession) -> None:
        self.user = user
        self.auth_session = auth_session

    @property
    def user_id(self) -> uuid.UUID:
        return self.user.id

    @property
    def csrf_hash(self) -> str:
        return self.auth_session.csrf_hash


async def load_auth_context(
    request: Request, db: DbSession, settings: SettingsDep
) -> AuthContext | None:
    token = request.cookies.get(settings.cookie_name)
    if not token:
        return None
    token_hash = security.sha256_hex(token)
    row = (
        await db.execute(
            select(AuthSession, User)
            .join(User, User.id == AuthSession.user_id)
            .where(
                AuthSession.token_hash == token_hash,
                AuthSession.revoked_at.is_(None),
                User.is_active.is_(True),
            )
        )
    ).first()
    if row is None:
        return None
    auth_session, user = row
    now = request.state.now
    if auth_session.expires_at <= now:
        return None
    if (now - auth_session.last_seen_at).total_seconds() > settings.session_idle_seconds:
        return None
    # 闲置续期：距上次刷新超过 60 秒才写库，避免每次请求都写。
    if (now - auth_session.last_seen_at).total_seconds() > 60:
        auth_session.last_seen_at = now
        await db.commit()
    return AuthContext(user, auth_session)


async def require_user(request: Request, db: DbSession, settings: SettingsDep) -> AuthContext:
    ctx = await load_auth_context(request, db, settings)
    if ctx is None:
        raise err(*NOT_AUTHENTICATED)
    return ctx


CurrentUser = Annotated[AuthContext, Depends(require_user)]


async def require_csrf(request: Request, ctx: CurrentUser, settings: SettingsDep) -> None:
    """写操作统一校验 CSRF 与 Origin。"""
    if request.method in SAFE_METHODS:
        return
    origin = request.headers.get("origin")
    if origin is not None and origin not in settings.allowed_origin_list:
        raise err(*CSRF_INVALID)
    csrf = request.headers.get("x-csrf-token")
    if not csrf or not ctx.csrf_hash or security.sha256_hex(csrf) != ctx.csrf_hash:
        raise err(*CSRF_INVALID)


CsrfGuard = Depends(require_csrf)


async def require_member(
    course_id: uuid.UUID, ctx: AuthContext, db: AsyncSession
) -> CourseMember:
    """对象级课程成员校验：非成员一律 404，成员但角色不足由调用方判定。"""
    row = (
        await db.execute(
            select(CourseMember).where(
                CourseMember.course_id == course_id, CourseMember.user_id == ctx.user_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise err(*NOT_FOUND)
    return row


async def require_course(course_id: uuid.UUID, ctx: AuthContext, db: AsyncSession) -> Course:
    membership = await require_member(course_id, ctx, db)
    course = (
        await db.execute(select(Course).where(Course.id == membership.course_id))
    ).scalar_one()
    if not course.is_enabled:
        raise err(*NOT_FOUND)
    return course


async def require_course_admin_or_member(
    course_id: uuid.UUID, ctx: AuthContext, db: AsyncSession
) -> tuple[Course, CourseMember | None]:
    """成员管理专用：管理员可管理成员关系，但不因此获得课程内容访问权。"""
    if ctx.user.role == "admin":
        course = (
            await db.execute(select(Course).where(Course.id == course_id))
        ).scalar_one_or_none()
        if course is None or not course.is_enabled:
            raise err(*NOT_FOUND)
        return course, None
    member = await require_member(course_id, ctx, db)
    course = (
        await db.execute(select(Course).where(Course.id == course_id))
    ).scalar_one()
    if not course.is_enabled:
        raise err(*NOT_FOUND)
    return course, member


def ensure_teacher(membership: CourseMember) -> None:
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)


def require_teacher_or_admin(ctx: AuthContext, membership: CourseMember) -> None:
    if membership.role != MemberRole.teacher and ctx.user.role != "admin":
        raise err(*FORBIDDEN)


def require_admin(ctx: AuthContext) -> None:
    if ctx.user.role != "admin":
        raise err(*FORBIDDEN)


def encode_cursor(created_at: Any, row_id: uuid.UUID) -> str:
    raw = json.dumps({"c": created_at.isoformat(), "i": str(row_id)}).encode()
    return base64.urlsafe_b64encode(raw).decode()


def decode_cursor(cursor: str | None) -> tuple[datetime, uuid.UUID] | None:
    if not cursor:
        return None
    try:
        raw = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(raw["c"]), uuid.UUID(raw["i"])
    except (ValueError, KeyError, binascii.Error, TypeError):
        raise err(*VALIDATION_ERROR)


def pagination_params(
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None),
) -> tuple[int, tuple[datetime, uuid.UUID] | None]:
    return limit, decode_cursor(cursor)
