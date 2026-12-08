"""生成合成演示语料、导入资料并发布课程索引。

用法（项目根目录）：
    COURSEQA_ADMIN_PASSWORD='...' python scripts/seed_demo.py

脚本只写入 COURSEQA_STORAGE_ROOT 下的私有目录与本地数据库；
所有 PDF 均标注“合成演示语料”，不代表真实课程资料。
"""

from __future__ import annotations

import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from bootstrap import DEMO_COURSE, bootstrap
from courseqa.config import get_settings
from courseqa.domains.documents.service import (
    create_document,
    upload_version,
)
from courseqa.domains.documents.storage import Storage
from courseqa.domains.indexing.service import (
    build_index,
    create_index,
    publish_index,
)
from courseqa.domains.ingestion.service import process_version
from courseqa.infrastructure.database import create_engine_and_session
from courseqa.infrastructure.orm import (
    Course,
    Document,
    DocumentVersion,
    IndexVersion,
    JobStatus,
    User,
    VersionStatus,
)
from demo_corpus import generate_demo_pdfs
from sqlalchemy import select


async def seed() -> None:
    settings = get_settings()
    await bootstrap(demo=True)
    pdfs = generate_demo_pdfs(settings.project_root / "var" / "demo")
    storage = Storage(settings.storage_path)
    storage.ensure_ready()
    engine, session_factory = create_engine_and_session(settings)
    async with session_factory() as db:
        teacher = (
            await db.execute(select(User).where(User.username == "teacher_demo"))
        ).scalar_one()
        course = (
            await db.execute(select(Course).where(Course.name == DEMO_COURSE))
        ).scalar_one()
        ready_versions: list[DocumentVersion] = []
        for spec, path in pdfs:
            document = (
                await db.execute(
                    select(Document).where(
                        Document.course_id == course.id, Document.title == spec.title
                    )
                )
            ).scalar_one_or_none()
            if document is None:
                document = await create_document(
                    db,
                    course=course,
                    created_by=teacher.id,
                    title=spec.title,
                    source=spec.source,
                    authorization_basis=spec.authorization_basis,
                    external_processing_allowed=spec.external_processing_allowed,
                )
                await db.flush()
            versions = list(
                (
                    await db.execute(
                        select(DocumentVersion)
                        .where(DocumentVersion.document_id == document.id)
                        .order_by(DocumentVersion.version_no.desc())
                    )
                ).scalars()
            )
            version = versions[0] if versions else None
            if version is None or version.status in (VersionStatus.failed, VersionStatus.uploaded):
                if version is not None:
                    version.status = VersionStatus.uploaded
                    version.error_code = None
                    await db.flush()
                data = path.read_bytes()
                version, job, _ = await upload_version(
                    db,
                    document=document,
                    uploader_id=teacher.id,
                    filename=path.name,
                    content_type="application/pdf",
                    data=data,
                    settings=settings,
                    storage=storage,
                )
                await db.flush()
                chunks = await process_version(db, version.id, settings, storage)
                job.status = JobStatus.succeeded
                job.finished_at = datetime.now(UTC)
                job.last_error_code = None
                await db.commit()
                print(f"已导入：{spec.title}（{version.page_count} 页，{chunks} 个片段）")
                version = (
                    await db.execute(
                        select(DocumentVersion).where(DocumentVersion.id == version.id)
                    )
                ).scalar_one()
            else:
                print(f"已存在：{spec.title}（状态 {version.status.value}）")
            if version.status == VersionStatus.ready:
                ready_versions.append(version)

        if not ready_versions:
            raise SystemExit("没有可用版本，索引未构建。")
        version_ids = [version.id for version in ready_versions]
        active_id = course.active_index_id
        if active_id is not None:
            current = set(
                (
                    await db.execute(
                        select(IndexVersion.version_id).where(
                            IndexVersion.index_id == active_id
                        )
                    )
                ).scalars()
            )
            if current == set(version_ids):
                print(f"活跃索引已包含全部演示版本：{active_id}")
                await engine.dispose()
                return
        index, job = await create_index(
            db,
            course_id=course.id,
            version_ids=version_ids,
            created_by=teacher.id,
            settings=settings,
        )
        await db.commit()
        count = await build_index(db, index.id)
        job_row = await db.get(type(job), job.id)
        if job_row is not None:
            job_row.status = JobStatus.succeeded
            job_row.finished_at = datetime.now(UTC)
        await db.commit()
        published = await publish_index(
            db, index_id=index.id, expected_active_index_id=active_id
        )
        await db.commit()
        print(f"已发布索引：{published.id}（{count} 个片段）")
        print("演示数据准备完成。")
    await engine.dispose()


def main() -> None:
    asyncio.run(seed())


if __name__ == "__main__":
    main()
