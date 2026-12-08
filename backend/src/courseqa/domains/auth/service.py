"""服务端会话认证与登录限速。"""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from courseqa.config import Settings
from courseqa.domains.auth import security
from courseqa.infrastructure.orm import AuthSession, User

# 进程内失败计数：单实例部署足够；多实例部署需改用共享存储（部署说明中注明）。
_login_failures: dict[str, list[float]] = {}


def utcnow() -> datetime:
    return datetime.now(UTC)


def _failure_key(username: str, client: str) -> str:
    return f"{username.casefold()}|{client}"


def is_login_locked(username: str, client: str, settings: Settings) -> bool:
    now = time.monotonic()
    stamps = [t for t in _login_failures.get(_failure_key(username, client), []) if now - t < settings.login_lock_seconds]
    _login_failures[_failure_key(username, client)] = stamps
    return len(stamps) >= settings.login_max_failures


def note_login_failure(username: str, client: str) -> None:
    _login_failures.setdefault(_failure_key(username, client), []).append(time.monotonic())


def clear_login_failures(username: str, client: str) -> None:
    _login_failures.pop(_failure_key(username, client), None)


async def find_user(db: AsyncSession, username: str) -> User | None:
    return (
        await db.execute(select(User).where(User.username == username))
    ).scalar_one_or_none()


async def authenticate(db: AsyncSession, username: str, password: str) -> User | None:
    user = await find_user(db, username)
    if user is None:
        # 固定代价：账号不存在时也执行一次散列，减少时序差异。
        security.hash_password("not-a-real-password")
        return None
    if not user.is_active or not security.verify_password(password, user.password_hash):
        return None
    return user


def new_session(db: AsyncSession, user: User, settings: Settings) -> tuple[AuthSession, str, str]:
    token = security.new_session_token()
    csrf_token = security.new_csrf_token()
    now = utcnow()
    row = AuthSession(
        user_id=user.id,
        token_hash=security.sha256_hex(token),
        csrf_hash=security.sha256_hex(csrf_token),
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(seconds=settings.session_ttl_seconds),
    )
    db.add(row)
    return row, token, csrf_token


async def revoke_session(db: AsyncSession, row: AuthSession) -> None:
    row.revoked_at = utcnow()


async def revoke_all_sessions(db: AsyncSession, user_id: uuid.UUID) -> None:
    rows = (
        await db.execute(
            select(AuthSession).where(
                AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None)
            )
        )
    ).scalars()
    now = utcnow()
    for row in rows:
        row.revoked_at = now
