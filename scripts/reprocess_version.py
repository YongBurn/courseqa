"""重新解析一个已导入版本（用于 OCR/分块策略升级后重建页与片段）。

用法：
    python scripts/reprocess_version.py --version-id <uuid>
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from courseqa.config import get_settings  # noqa: E402
from courseqa.domains.documents.storage import Storage  # noqa: E402
from courseqa.domains.ingestion.service import process_version  # noqa: E402
from courseqa.infrastructure.database import create_engine_and_session  # noqa: E402
from courseqa.infrastructure.orm import DocumentVersion, VersionStatus  # noqa: E402


async def main(version_id: str) -> None:
    settings = get_settings()
    engine, factory = create_engine_and_session(settings)
    try:
        async with factory() as db:
            version = await db.get(DocumentVersion, version_id)
            if version is None:
                raise SystemExit("版本不存在")
            if version.status == VersionStatus.revoked:
                raise SystemExit("版本已撤销，不能重新解析")
            version.status = VersionStatus.uploaded
            version.error_code = None
            await db.commit()
            count = await process_version(db, version.id, settings, Storage(settings.storage_path))
            await db.commit()
            print(f"重新解析完成：{count} 个片段")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--version-id", required=True)
    args = parser.parse_args()
    asyncio.run(main(args.version_id))
