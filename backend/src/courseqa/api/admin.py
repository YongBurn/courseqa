"""系统管理员：受控账号管理与课程分配。管理员不因身份自动获得课程内容访问权。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from courseqa.api.deps import CurrentUser, DbSession, require_admin, require_csrf
from courseqa.api.schemas import (
    CreateCourseRequest,
    CreateUserRequest,
    ResetPasswordRequest,
    UpdateUserRequest,
)
from courseqa.api.serializers import course_payload, user_payload
from courseqa.domains.audit import service as audit
from courseqa.domains.auth import security
from courseqa.domains.auth.service import revoke_all_sessions
from courseqa.domains.courses.service import create_course
from courseqa.errors import NOT_FOUND, err
from courseqa.infrastructure.orm import User, UserRole

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_csrf)])


@router.post("/users", status_code=201)
async def create_user(
    payload: CreateUserRequest, ctx: CurrentUser, db: DbSession, request: Request
) -> dict:
    require_admin(ctx)
    existing = (
        await db.execute(select(User.id).where(User.username == payload.username))
    ).scalar_one_or_none()
    if existing is not None:
        raise err("USERNAME_TAKEN", "该用户名已存在。", 409)
    user = User(
        username=payload.username,
        password_hash=security.hash_password(payload.password),
        display_name=payload.display_name.strip(),
        role=UserRole(payload.role),
    )
    db.add(user)
    await db.flush()
    audit.record(
        db,
        action="user_created",
        user_id=ctx.user_id,
        object_type="user",
        object_id=user.id,
        request_id=getattr(request.state, "request_id", None),
        detail={"role": user.role.value},
    )
    await db.commit()
    return {"user": user_payload(user)}


@router.patch("/users/{user_id}")
async def update_user(
    user_id: uuid.UUID,
    payload: UpdateUserRequest,
    ctx: CurrentUser,
    db: DbSession,
    request: Request,
) -> dict:
    require_admin(ctx)
    user = await db.get(User, user_id)
    if user is None:
        raise err(*NOT_FOUND)
    if user.id == ctx.user_id and not payload.is_active:
        raise err("CANNOT_DISABLE_SELF", "不能禁用当前登录的管理员账号。", 409)
    user.is_active = payload.is_active
    if not payload.is_active:
        await revoke_all_sessions(db, user.id)
    audit.record(
        db,
        action="user_status_changed",
        user_id=ctx.user_id,
        object_type="user",
        object_id=user.id,
        request_id=getattr(request.state, "request_id", None),
        detail={"status": "active" if payload.is_active else "disabled"},
    )
    await db.commit()
    return {"user": user_payload(user)}


@router.post("/users/{user_id}/password")
async def reset_password(
    user_id: uuid.UUID,
    payload: ResetPasswordRequest,
    ctx: CurrentUser,
    db: DbSession,
    request: Request,
) -> dict:
    require_admin(ctx)
    user = await db.get(User, user_id)
    if user is None:
        raise err(*NOT_FOUND)
    user.password_hash = security.hash_password(payload.password)
    await revoke_all_sessions(db, user.id)
    audit.record(
        db,
        action="password_reset",
        user_id=ctx.user_id,
        object_type="user",
        object_id=user.id,
        request_id=getattr(request.state, "request_id", None),
    )
    await db.commit()
    return {"status": "password_reset"}


@router.get("/users")
async def list_users(ctx: CurrentUser, db: DbSession, q: str = "") -> dict:
    require_admin(ctx)
    query = select(User).order_by(User.username)
    if q:
        query = query.where(User.username.ilike(f"%{q}%") | User.display_name.ilike(f"%{q}%"))
    users = list((await db.execute(query.limit(50))).scalars())
    return {"items": [user_payload(user) for user in users]}


@router.post("/courses", status_code=201)
async def admin_create_course(
    payload: CreateCourseRequest, ctx: CurrentUser, db: DbSession, request: Request
) -> dict:
    require_admin(ctx)
    course = await create_course(
        db,
        name=payload.name,
        description=payload.description,
        teacher_id=payload.teacher_id,
        created_by=ctx.user_id,
    )
    audit.record(
        db,
        action="course_created",
        user_id=ctx.user_id,
        course_id=course.id,
        object_type="course",
        object_id=course.id,
        request_id=getattr(request.state, "request_id", None),
    )
    await db.commit()
    return {"course": course_payload(course)}
