"""运行时能力与限制的公开说明；不包含端点、密钥或内部拓扑。"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Request
from sqlalchemy import select

from courseqa.api.deps import DbSession, SettingsDep
from courseqa.domain_meta import embedding_label, generation_label
from courseqa.infrastructure.orm import SystemStatus
from courseqa.infrastructure.vector_type import current_vector_mode

router = APIRouter(tags=["meta"])


@router.get("/meta")
async def runtime_meta(settings: SettingsDep, db: DbSession, request: Request) -> dict:
    rows = {
        row.key: row.value
        for row in (
            await db.execute(
                select(SystemStatus).where(
                    SystemStatus.key.in_(["worker_heartbeat", "worker_status"])
                )
            )
        ).scalars()
    }
    heartbeat_raw = rows.get("worker_heartbeat")
    heartbeat_age = None
    if heartbeat_raw:
        try:
            heartbeat_age = int(
                (datetime.now(UTC) - datetime.fromisoformat(heartbeat_raw)).total_seconds()
            )
        except ValueError:
            heartbeat_age = None
    return {
        "environment": settings.environment,
        "limits": {
            "max_upload_bytes": settings.max_upload_bytes,
            "max_pdf_pages": settings.max_pdf_pages,
            "question_max_chars": settings.question_max_chars,
            "final_top_k": settings.final_top_k,
        },
        "embedding": {
            "backend": settings.embedding_backend,
            "model": settings.embedding_model
            if settings.embedding_backend != "hash"
            else "dev-hash-embedding",
            "revision": settings.embedding_revision
            if settings.embedding_backend != "hash"
            else "dev-hash-v2",
            "dimension": settings.embedding_dim,
            "label": embedding_label(settings),
        },
        "generation": {
            "backend": settings.generation_backend,
            "label": generation_label(settings),
            "external": settings.model_endpoint_mode == "external",
        },
        "worker": {
            "status": rows.get("worker_status"),
            "last_heartbeat": heartbeat_raw,
            "heartbeat_age_seconds": heartbeat_age,
            "healthy": heartbeat_age is not None and heartbeat_age < 60,
        },
        "storage": {
            "writable": settings.storage_path.is_dir() and settings.storage_path.exists(),
        },
        "ocr": {
            "backend": settings.ocr_backend,
            "enabled": settings.ocr_backend != "none",
            "note": "仅对无可提取文本的扫描页做本地 OCR；默认关闭，识别质量需人工抽查。",
        },
        "vector_mode": current_vector_mode(),
        "request_id": getattr(request.state, "request_id", None),
    }
