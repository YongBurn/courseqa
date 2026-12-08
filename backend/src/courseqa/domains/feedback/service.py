"""答案反馈：本人提交/更新，课程教师在授权范围内查看与处理。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from courseqa.errors import FEEDBACK_NOT_ALLOWED, NOT_FOUND, err
from courseqa.infrastructure.orm import (
    Feedback,
    FeedbackRating,
    FeedbackStatus,
    MessageRole,
    MessageState,
    QaMessage,
    User,
)

REASONS = {
    "incorrect_answer",
    "missing_evidence",
    "citation_unsupported",
    "hard_to_understand",
    "other",
}


async def upsert_feedback(
    db: AsyncSession,
    *,
    message: QaMessage,
    user: User,
    rating: str,
    reason_category: str,
    comment: str,
) -> Feedback:
    if message.role != MessageRole.assistant or message.user_id != user.id:
        raise err(*FEEDBACK_NOT_ALLOWED)
    if message.state != MessageState.answered:
        raise err(*FEEDBACK_NOT_ALLOWED)
    row = (
        await db.execute(
            select(Feedback).where(
                Feedback.message_id == message.id, Feedback.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = Feedback(
            message_id=message.id,
            user_id=user.id,
            course_id=message.course_id,
            rating=FeedbackRating(rating),
            reason_category=reason_category,
            comment=comment.strip()[:2000],
            status=FeedbackStatus.open,
        )
        db.add(row)
    else:
        row.rating = FeedbackRating(rating)
        row.reason_category = reason_category
        row.comment = comment.strip()[:2000]
        row.updated_at = datetime.now(UTC)
    await db.flush()
    return row


async def list_course_feedback(
    db: AsyncSession, *, course_id: uuid.UUID, limit: int
) -> list[tuple[Feedback, QaMessage, str | None]]:
    rows = (
        await db.execute(
            select(Feedback, QaMessage)
            .join(QaMessage, QaMessage.id == Feedback.message_id)
            .where(Feedback.course_id == course_id)
            .order_by(Feedback.updated_at.desc(), Feedback.id.desc())
            .limit(limit)
        )
    ).all()
    result: list[tuple[Feedback, QaMessage, str | None]] = []
    for feedback, answer in rows:
        question = (
            await db.execute(
                select(QaMessage.content).where(QaMessage.id == answer.reply_to_id)
            )
        ).scalar_one_or_none()
        result.append((feedback, answer, question))
    return result


async def get_feedback(db: AsyncSession, feedback_id: uuid.UUID, course_id: uuid.UUID) -> Feedback:
    row = (
        await db.execute(
            select(Feedback).where(
                Feedback.id == feedback_id, Feedback.course_id == course_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise err(*NOT_FOUND)
    return row
