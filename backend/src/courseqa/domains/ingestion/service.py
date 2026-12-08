"""资料导入：物理页提取、分块、嵌入与版本状态落库。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from courseqa.config import Settings
from courseqa.domains.documents.pdf import extract_pages
from courseqa.domains.documents.storage import Storage
from courseqa.domains.ingestion.chunking import chunk_page
from courseqa.domains.ingestion.embeddings import build_provider, embed_texts
from courseqa.errors import FORBIDDEN, NOT_FOUND, UNSUPPORTED_PDF, err
from courseqa.infrastructure.orm import (
    Chunk,
    Document,
    DocumentStatus,
    DocumentVersion,
    Page,
    VersionStatus,
)

DETERMINISTIC_CODES = {
    "UNSUPPORTED_PDF",
    "INVALID_PDF",
    "NO_EXTRACTABLE_TEXT",
    "TOO_MANY_PAGES",
}


async def process_version(
    db: AsyncSession, version_id: uuid.UUID, settings: Settings, storage: Storage
) -> int:
    """解析并写入一个资料版本，返回片段数。失败时由调用方记录错误码。"""
    row = (
        await db.execute(
            select(DocumentVersion, Document)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(DocumentVersion.id == version_id)
        )
    ).first()
    if row is None:
        raise err(*NOT_FOUND)
    version, document = row
    if version.status == VersionStatus.revoked or document.status == DocumentStatus.revoked:
        raise err(*FORBIDDEN)
    data = storage.read(version.storage_key)
    try:
        from courseqa.domains.documents.ocr import OcrError, build_ocr_engine

        ocr_engine = build_ocr_engine(settings)
    except OcrError as exc:
        raise err("OCR_UNAVAILABLE", f"OCR 初始化失败：{exc}", 503)
    pages = extract_pages(
        data, ocr_engine=ocr_engine, ocr_scale=settings.ocr_render_scale
    )

    version.status = VersionStatus.processing
    await db.flush()

    # 幂等替换：同一版本重试时先清空旧页与旧片段，唯一约束兜底。
    await db.execute(delete(Chunk).where(Chunk.version_id == version.id))
    await db.execute(delete(Page).where(Page.version_id == version.id))
    await db.flush()

    provider = build_provider(settings)
    chunk_total = 0
    for page in pages:
        page_row = Page(
            version_id=version.id,
            page_no=page.page_no,
            char_count=page.char_count,
            is_empty=page.is_empty,
            text=page.text,
            normalized_text=page.normalized_text,
            warning=page.warning,
        )
        db.add(page_row)
        await db.flush()
        drafts = chunk_page(
            page.normalized_text,
            mode="fixed" if page.ocr else settings.chunk_mode,
            target_tokens=settings.chunk_target_tokens,
            overlap_tokens=settings.chunk_overlap_tokens,
        )
        if not drafts:
            continue
        vectors = embed_texts(provider, [draft.text for draft in drafts], settings.embedding_dim)
        for draft, vector in zip(drafts, vectors, strict=True):
            db.add(
                Chunk(
                    version_id=version.id,
                    page_id=page_row.id,
                    page_no=page.page_no,
                    ordinal=draft.ordinal,
                    heading_path=draft.heading_path,
                    text=draft.text,
                    token_count=draft.token_count,
                    content_hash=draft.content_hash,
                    embedding_model=provider.model,
                    embedding_revision=provider.revision,
                    embedding=vector,
                )
            )
            chunk_total += 1
    if chunk_total == 0:
        raise err(
            "NO_EXTRACTABLE_TEXT",
            "PDF 中没有可用于检索的文字片段，无法导入。",
            422,
        )
    # OCR 可能持续较长时间；落库前重新读取状态，撤销后不得再变为 ready。
    await db.refresh(version)
    await db.refresh(document)
    if version.status == VersionStatus.revoked or document.status == DocumentStatus.revoked:
        raise err(*FORBIDDEN)
    version.page_count = len(pages)
    version.chunk_count = chunk_total
    version.status = VersionStatus.ready
    version.ready_at = datetime.now(UTC)
    version.error_code = None
    await db.flush()
    return chunk_total


def mark_version_failed(version: DocumentVersion, code: str, message: str) -> None:
    version.status = VersionStatus.failed
    version.error_code = code
    version.chunk_count = 0
    version.page_count = version.page_count or None
    _ = message


__all__ = ["DETERMINISTIC_CODES", "UNSUPPORTED_PDF", "mark_version_failed", "process_version"]
