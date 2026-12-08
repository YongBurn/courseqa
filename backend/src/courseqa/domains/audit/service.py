"""最小化审计记录。

审计只保存操作者、动作、对象标识、请求编号与脱敏后的事实字段；
不得写入问题原文、资料正文、令牌、密钥或完整异常堆栈。
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from courseqa.infrastructure.orm import AuditLog


def _safe_detail(detail: dict | None) -> dict:
    if not detail:
        return {}
    allowed = {
        "reason",
        "role",
        "count",
        "status",
        "from_status",
        "to_status",
        "error_code",
        "version_no",
        "page_count",
        "chunk_count",
        "endpoint_mode",
        "source",
        "duplicate",
    }
    cleaned: dict[str, object] = {}
    for key, value in detail.items():
        if key in allowed and isinstance(value, (str, int, float, bool)) or value is None:
            if isinstance(value, str) and len(value) > 200:
                value = value[:200]
            cleaned[key] = value
    return cleaned


def record(
    db: AsyncSession,
    *,
    action: str,
    user_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    object_type: str | None = None,
    object_id: str | uuid.UUID | None = None,
    request_id: str | None = None,
    detail: dict | None = None,
) -> AuditLog:
    row = AuditLog(
        user_id=user_id,
        course_id=course_id,
        action=action,
        object_type=object_type,
        object_id=str(object_id) if object_id is not None else None,
        request_id=request_id,
        detail=_safe_detail(detail),
    )
    db.add(row)
    return row
