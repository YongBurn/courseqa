"""答案反馈与教师处理。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from courseqa.api.deps import CurrentUser, DbSession, require_csrf, require_member
from courseqa.api.schemas import FeedbackPatchRequest, FeedbackRequest
from courseqa.domains.audit import service as audit
from courseqa.domains.feedback.service import get_feedback, list_course_feedback, upsert_feedback
from courseqa.errors import FORBIDDEN, NOT_FOUND, err
from courseqa.infrastructure.orm import (
    Citation,
    Feedback,
    FeedbackStatus,
    MemberRole,
    QaMessage,
    User,
)

router = APIRouter(tags=["feedback"])


@router.put("/messages/{message_id}/feedback", dependencies=[Depends(require_csrf)])
async def submit_feedback(
    message_id: uuid.UUID,
    payload: FeedbackRequest,
    ctx: CurrentUser,
    db: DbSession,
    request: Request,
) -> dict:
    message = await db.get(QaMessage, message_id)
    if message is None:
        raise err(*NOT_FOUND)
    await require_member(message.course_id, ctx, db)
    row = await upsert_feedback(
        db,
        message=message,
        user=ctx.user,
        rating=payload.rating,
        reason_category=payload.reason_category,
        comment=payload.comment,
    )
    audit.record(
        db,
        action="feedback_submitted",
        user_id=ctx.user_id,
        course_id=message.course_id,
        object_type="feedback",
        object_id=row.id,
        request_id=getattr(request.state, "request_id", None),
        detail={"reason": row.reason_category},
    )
    await db.commit()
    return {
        "feedback": {
            "feedback_id": str(row.id),
            "message_id": str(row.message_id),
            "rating": row.rating.value,
            "reason_category": row.reason_category,
            "comment": row.comment,
            "status": row.status.value,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }
    }


@router.get("/courses/{course_id}/feedback")
async def course_feedback(course_id: uuid.UUID, ctx: CurrentUser, db: DbSession) -> dict:
    membership = await require_member(course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    rows = await list_course_feedback(db, course_id=course_id, limit=100)
    items = []
    for feedback, answer, question in rows:
        student = await db.get(User, feedback.user_id)
        citations = list(
            (
                await db.execute(
                    select(Citation).where(Citation.message_id == answer.id)
                )
            ).scalars()
        )
        items.append(
            {
                "feedback_id": str(feedback.id),
                "message_id": str(feedback.message_id),
                "rating": feedback.rating.value,
                "reason_category": feedback.reason_category,
                "comment": feedback.comment,
                "status": feedback.status.value,
                "handled_note": feedback.handled_note,
                "created_at": feedback.created_at.isoformat() if feedback.created_at else None,
                "updated_at": feedback.updated_at.isoformat() if feedback.updated_at else None,
                "student": {
                    "username": student.username if student else None,
                    "display_name": student.display_name if student else None,
                },
                "question": question,
                "answer": answer.content,
                "citations": [
                    {"label": citation.label, "page_no": citation.page_no}
                    for citation in citations
                ],
            }
        )
    return {"items": items}


@router.patch("/feedback/{feedback_id}", dependencies=[Depends(require_csrf)])
async def update_feedback(
    feedback_id: uuid.UUID,
    payload: FeedbackPatchRequest,
    ctx: CurrentUser,
    db: DbSession,
    request: Request,
) -> dict:
    feedback = await db.get(Feedback, feedback_id)
    if feedback is None:
        raise err(*NOT_FOUND)
    membership = await require_member(feedback.course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    row = await get_feedback(db, feedback_id, feedback.course_id)
    row.status = FeedbackStatus(payload.status)
    row.handled_note = payload.handled_note.strip()[:512]
    row.handled_by = ctx.user_id
    audit.record(
        db,
        action="feedback_status_changed",
        user_id=ctx.user_id,
        course_id=feedback.course_id,
        object_type="feedback",
        object_id=row.id,
        request_id=getattr(request.state, "request_id", None),
        detail={"status": row.status.value},
    )
    await db.commit()
    return {"feedback_id": str(row.id), "status": row.status.value}
