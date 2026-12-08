"""课程列表、详情与成员管理。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from courseqa.api.deps import (
    CurrentUser,
    DbSession,
    require_course,
    require_course_admin_or_member,
    require_csrf,
    require_member,
)
from courseqa.api.schemas import MemberRequest
from courseqa.api.serializers import course_payload, user_payload
from courseqa.domains.audit import service as audit
from courseqa.domains.courses.service import (
    add_or_update_member,
    list_members,
    list_user_courses,
    remove_member,
)
from courseqa.errors import FORBIDDEN, INVALID_MEMBER_ROLE, NOT_FOUND, err
from courseqa.infrastructure.orm import MemberRole, User

router = APIRouter(prefix="/courses", tags=["courses"])


@router.get("")
async def list_courses(ctx: CurrentUser, db: DbSession) -> dict:
    rows = await list_user_courses(db, ctx.user_id)
    return {"items": [course_payload(course, member) for course, member in rows]}


@router.get("/{course_id}")
async def course_detail(course_id: uuid.UUID, ctx: CurrentUser, db: DbSession) -> dict:
    member = await require_member(course_id, ctx, db)
    course = await require_course(course_id, ctx, db)
    return {"course": course_payload(course, member)}


@router.get("/{course_id}/members")
async def course_members(course_id: uuid.UUID, ctx: CurrentUser, db: DbSession) -> dict:
    _, member = await require_course_admin_or_member(course_id, ctx, db)
    if member is not None and member.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    rows = await list_members(db, course_id)
    return {
        "items": [
            {
                **user_payload(user),
                "member_role": row.role.value,
                "joined_at": row.joined_at.isoformat(),
            }
            for row, user in rows
        ]
    }


@router.post("/{course_id}/members", status_code=201, dependencies=[Depends(require_csrf)])
async def add_member(
    course_id: uuid.UUID,
    payload: MemberRequest,
    ctx: CurrentUser,
    db: DbSession,
    request: Request,
) -> dict:
    _, membership = await require_course_admin_or_member(course_id, ctx, db)
    if membership is not None and membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    if payload.role == "teacher" and ctx.user.role != "admin":
        raise err(*FORBIDDEN)
    target: User | None = None
    if payload.user_id is not None:
        target = await db.get(User, payload.user_id)
    elif payload.username:
        target = (
            await db.execute(select(User).where(User.username == payload.username))
        ).scalar_one_or_none()
    if target is None or not target.is_active:
        raise err(*NOT_FOUND)
    role = MemberRole(payload.role)
    if role not in (MemberRole.teacher, MemberRole.student):
        raise err(*INVALID_MEMBER_ROLE)
    member = await add_or_update_member(db, course_id=course_id, user=target, role=role)
    audit.record(
        db,
        action="member_added",
        user_id=ctx.user_id,
        course_id=course_id,
        object_type="user",
        object_id=target.id,
        request_id=getattr(request.state, "request_id", None),
        detail={"role": role.value},
    )
    await db.commit()
    return {
        "member": {
            "course_id": str(course_id),
            "user_id": str(target.id),
            "role": member.role.value,
        }
    }


@router.delete("/{course_id}/members/{user_id}", dependencies=[Depends(require_csrf)])
async def delete_member(
    course_id: uuid.UUID,
    user_id: uuid.UUID,
    ctx: CurrentUser,
    db: DbSession,
    request: Request,
) -> dict:
    _, membership = await require_course_admin_or_member(course_id, ctx, db)
    if membership is not None and membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    target = await db.get(User, user_id)
    if target is None:
        raise err(*NOT_FOUND)
    await remove_member(db, course_id=course_id, user_id=user_id)
    audit.record(
        db,
        action="member_removed",
        user_id=ctx.user_id,
        course_id=course_id,
        object_type="user",
        object_id=user_id,
        request_id=getattr(request.state, "request_id", None),
    )
    await db.commit()
    return {"status": "removed"}
