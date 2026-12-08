"""课程审计记录查看（仅课程教师，脱敏字段）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter
from sqlalchemy import select

from courseqa.api.deps import CurrentUser, DbSession, require_member
from courseqa.api.serializers import audit_payload
from courseqa.errors import FORBIDDEN, err
from courseqa.infrastructure.orm import AuditLog, MemberRole

router = APIRouter(tags=["audit"])


@router.get("/courses/{course_id}/audit")
async def course_audit(
    course_id: uuid.UUID, ctx: CurrentUser, db: DbSession, limit: int = 50
) -> dict:
    membership = await require_member(course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    limit = max(1, min(limit, 100))
    rows = list(
        (
            await db.execute(
                select(AuditLog)
                .where(AuditLog.course_id == course_id)
                .order_by(AuditLog.created_at.desc())
                .limit(limit)
            )
        ).scalars()
    )
    return {"items": [audit_payload(row) for row in rows]}
