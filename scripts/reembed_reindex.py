"""用当前嵌入配置重建课程内所有 ready 版本，并生成新的索引快照。

用法：
    python scripts/reembed_reindex.py --course-id <uuid>
    python scripts/reembed_reindex.py --course-name "数据库原理（合成演示课程）"

注意：换嵌入模型后必须重建；旧索引会保留但被新发布快照取代。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from courseqa.config import get_settings
from courseqa.domains.documents.storage import Storage
from courseqa.domains.indexing.service import build_index, create_index, publish_index
from courseqa.domains.ingestion.embeddings import build_provider, embed_texts
from courseqa.domains.ingestion.service import process_version
from courseqa.infrastructure.database import create_engine_and_session
from courseqa.infrastructure.orm import (
    Chunk,
    Course,
    Document,
    DocumentStatus,
    DocumentVersion,
    Job,
    JobStatus,
    Page,
    VersionStatus,
)
from sqlalchemy import func, select


async def main(course_id: str | None, course_name: str | None) -> None:
    settings = get_settings()
    engine, factory = create_engine_and_session(settings)
    try:
        async with factory() as db:
            if course_id:
                course = await db.get(Course, course_id)
            else:
                course = (
                    await db.execute(select(Course).where(Course.name == course_name))
                ).scalar_one_or_none()
            if course is None:
                raise SystemExit("课程不存在")
            documents = (
                await db.execute(
                    select(Document)
                    .where(
                        Document.course_id == course.id,
                        Document.status == DocumentStatus.active,
                    )
                    .order_by(Document.created_at)
                )
            ).scalars().all()
            if not documents:
                raise SystemExit("没有活动资料可重建")
            print(f"课程：{course.name}；重建 {len(documents)} 份资料")
            new_versions: list[DocumentVersion] = []
            current_versions: list[DocumentVersion] = []
            for document in documents:
                source_version = (
                    await db.execute(
                        select(DocumentVersion)
                        .where(
                            DocumentVersion.document_id == document.id,
                            DocumentVersion.status != VersionStatus.revoked,
                        )
                        .order_by(DocumentVersion.version_no.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if source_version is None:
                    print(f"  跳过（无 ready 版本）：{document.title}")
                    continue
                embedding = (
                    await db.execute(
                        select(Chunk.embedding_model, func.count(Chunk.id))
                        .where(Chunk.version_id == source_version.id)
                        .group_by(Chunk.embedding_model)
                    )
                ).first()
                expected_model = (
                    "dev-hash-embedding"
                    if settings.embedding_backend == "hash"
                    else settings.embedding_model
                )
                if embedding and embedding[0] == expected_model and embedding[1] > 0:
                    print(f"  已是当前嵌入，跳过：{document.title}")
                    current_versions.append(source_version)
                    continue
                max_no = (
                    await db.execute(
                        select(func.max(DocumentVersion.version_no)).where(
                            DocumentVersion.document_id == document.id
                        )
                    )
                ).scalar_one()
                version = DocumentVersion(
                    document_id=document.id,
                    version_no=int(max_no or 0) + 1,
                    storage_key=source_version.storage_key,
                    original_filename=source_version.original_filename,
                    sha256=source_version.sha256,
                    byte_size=source_version.byte_size,
                    page_count=source_version.page_count,
                    status=VersionStatus.uploaded,
                    created_by=source_version.created_by,
                )
                db.add(version)
                await db.flush()
                source_chunks = (
                    await db.execute(
                        select(Chunk)
                        .where(Chunk.version_id == source_version.id)
                        .order_by(Chunk.page_no, Chunk.ordinal)
                    )
                ).scalars().all()
                if source_chunks:
                    source_pages = (
                        await db.execute(
                            select(Page)
                            .where(Page.version_id == source_version.id)
                            .order_by(Page.page_no)
                        )
                    ).scalars().all()
                    page_map: dict[object, Page] = {}
                    for page in source_pages:
                        copied = Page(
                            version_id=version.id,
                            page_no=page.page_no,
                            display_label=page.display_label,
                            char_count=page.char_count,
                            is_empty=page.is_empty,
                            text=page.text,
                            normalized_text=page.normalized_text,
                            warning=page.warning,
                        )
                        db.add(copied)
                        page_map[page.id] = copied
                    await db.flush()
                    provider = build_provider(settings)
                    vectors = embed_texts(
                        provider, [chunk.text for chunk in source_chunks], settings.embedding_dim
                    )
                    for chunk, vector in zip(source_chunks, vectors, strict=True):
                        db.add(
                            Chunk(
                                version_id=version.id,
                                page_id=page_map[chunk.page_id].id,
                                page_no=chunk.page_no,
                                ordinal=chunk.ordinal,
                                heading_path=chunk.heading_path,
                                text=chunk.text,
                                token_count=chunk.token_count,
                                content_hash=chunk.content_hash,
                                embedding_model=provider.model,
                                embedding_revision=provider.revision,
                                embedding=vector,
                            )
                        )
                    version.page_count = source_version.page_count
                    version.chunk_count = len(source_chunks)
                    version.status = VersionStatus.ready
                    await db.commit()
                    count = len(source_chunks)
                else:
                    await db.commit()
                    count = await process_version(
                        db, version.id, settings, Storage(settings.storage_path)
                    )
                    await db.commit()
                new_versions.append(version)
                current_versions.append(version)
                print(f"  {document.title}: v{version.version_no} / {count} 个片段")
            if not current_versions:
                raise SystemExit("没有可用的资料版本")
            version_ids = [version.id for version in current_versions]
            active = course.active_index_id
            index, job = await create_index(
                db,
                course_id=course.id,
                version_ids=version_ids,
                created_by=current_versions[0].created_by,
                settings=settings,
            )
            await db.commit()
            count = await build_index(db, index.id)
            job_row = await db.get(Job, job.id)
            if job_row is not None:
                job_row.status = JobStatus.succeeded
                job_row.finished_at = datetime.now(UTC)
            await db.commit()
            published = await publish_index(
                db, index_id=index.id, expected_active_index_id=active
            )
            await db.commit()
            print(
                f"新索引 {published.id} 已发布：{count} 个片段；config={published.config.get('embedding')}"
            )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--course-id", default=None)
    parser.add_argument("--course-name", default="数据库原理（合成演示课程）")
    args = parser.parse_args()
    asyncio.run(main(args.course_id, args.course_name))
