"""备份与恢复验证（FR19）。

用法：
    python scripts/ops_backup.py backup --out var/backups
    python scripts/ops_backup.py verify --backup var/backups/<ts>
    python scripts/ops_backup.py restore --backup var/backups/<ts> --target-db courseqa_restore --storage-root var/restore-files

备份包含 pg_dump 自定义格式、私有文件副本和 SHA-256 清单。
恢复只允许目标库名以 _restore 结尾，避免误覆盖生产库。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from courseqa.config import get_settings
from sqlalchemy.engine import make_url

PGBIN = ROOT / ".tools" / "pgsql" / "bin"
TABLES = ["users", "courses", "documents", "document_versions", "pages", "chunks", "index_builds", "qa_messages", "citations"]


def _tool(name: str) -> str:
    local = PGBIN / f"{name}.exe"
    if local.exists():
        return str(local)
    found = shutil.which(name)
    if not found:
        raise SystemExit(f"找不到 {name}，请安装 PostgreSQL 客户端或保留 .tools/pgsql。")
    return found


def _parts(url_text: str) -> dict:
    url = make_url(url_text)
    return {
        "host": url.host or "127.0.0.1",
        "port": str(url.port or 5432),
        "user": url.username or "postgres",
        "password": url.password or "",
        "database": url.database or "",
    }


def _env(password: str) -> dict[str, str]:
    env = dict(os.environ)
    env["PGPASSWORD"] = password
    env["PGCLIENTENCODING"] = "UTF8"
    return env


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _psql(url: dict, sql: str) -> str:
    result = subprocess.run(
        [
            _tool("psql"),
            "-h", url["host"], "-p", url["port"], "-U", url["user"],
            "-d", url["database"], "-t", "-A", "-c", sql,
        ],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_env(url["password"]),
    )
    if result.returncode != 0:
        raise SystemExit(result.stderr.strip())
    return result.stdout.strip()


def backup(out_root: Path) -> Path:
    settings = get_settings()
    url = _parts(settings.database_url)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = out_root / stamp
    target.mkdir(parents=True, exist_ok=False)
    dump = target / "db.dump"
    result = subprocess.run(
        [
            _tool("pg_dump"),
            "-h", url["host"], "-p", url["port"], "-U", url["user"],
            "-d", url["database"], "-Fc", "-f", str(dump),
        ],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_env(url["password"]),
    )
    if result.returncode != 0:
        raise SystemExit(result.stderr.strip())
    files_dir = target / "files"
    files_dir.mkdir()
    files = []
    if settings.storage_path.exists():
        for path in sorted(settings.storage_path.glob("*.pdf")):
            shutil.copy2(path, files_dir / path.name)
            files.append({"name": path.name, "size": path.stat().st_size, "sha256": _sha256(path)})
    counts = {table: int(_psql(url, f"SELECT count(*) FROM {table}") or 0) for table in TABLES}
    manifest = {
        "created_at": datetime.now(UTC).isoformat(),
        "database": {"host": url["host"], "port": url["port"], "name": url["database"]},
        "dump": {"name": dump.name, "size": dump.stat().st_size, "sha256": _sha256(dump)},
        "files": files,
        "row_counts": counts,
        "note": "备份包含业务数据与私有文件；请加密保存并限制访问，不得提交到公开仓库。",
    }
    (target / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"备份完成：{target}")
    print(json.dumps(counts, ensure_ascii=False))
    return target


def _load_manifest(backup_dir: Path) -> dict:
    manifest_path = backup_dir / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit("备份缺少 manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    dump = backup_dir / manifest["dump"]["name"]
    if _sha256(dump) != manifest["dump"]["sha256"]:
        raise SystemExit("数据库备份摘要不一致，拒绝恢复")
    for item in manifest["files"]:
        path = backup_dir / "files" / item["name"]
        if not path.exists() or _sha256(path) != item["sha256"]:
            raise SystemExit(f"文件摘要不一致：{item['name']}")
    return manifest


def verify(backup_dir: Path) -> None:
    manifest = _load_manifest(backup_dir)
    print("清单与摘要校验通过。")
    print(json.dumps(manifest["row_counts"], ensure_ascii=False, indent=2))
    print(f"文件数：{len(manifest['files'])}")
    print("注意：完整恢复验证请执行 restore 子命令并运行烟雾测试。")


def _admin_url() -> dict:
    settings = get_settings()
    url = _parts(settings.database_url)
    url["database"] = "postgres"
    env_password = os.getenv("COURSEQA_PG_ADMIN_PASSWORD", "")
    url["user"] = os.getenv("COURSEQA_PG_ADMIN_USER", "postgres")
    url["password"] = env_password or url["password"]
    return url


def restore(backup_dir: Path, target_db: str, storage_root: Path) -> None:
    if not target_db.endswith("_restore"):
        raise SystemExit("目标库名必须以 _restore 结尾")
    if storage_root.exists() and any(storage_root.iterdir()):
        raise SystemExit("目标文件目录必须为空，避免覆盖现有原文件")
    manifest = _load_manifest(backup_dir)
    admin = _admin_url()

    def admin_psql(sql: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                _tool("psql"),
                "-h", admin["host"], "-p", admin["port"], "-U", admin["user"],
                "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", sql,
            ],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=_env(admin["password"]),
        )

    for statement in (
        f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='{target_db}'",
        f"DROP DATABASE IF EXISTS {target_db}",
        f"CREATE DATABASE {target_db} ENCODING 'UTF8' TEMPLATE template0",
    ):
        result = admin_psql(statement)
        if result.returncode != 0:
            raise SystemExit(result.stderr.strip())
    restore_result = subprocess.run(
        [_tool("pg_restore"), "-h", admin["host"], "-p", admin["port"], "-U", admin["user"],
         "-d", target_db, "--no-owner", str(backup_dir / manifest["dump"]["name"])],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_env(admin["password"]),
    )
    if restore_result.returncode != 0:
        raise SystemExit(restore_result.stderr.strip())
    storage_root.mkdir(parents=True, exist_ok=True)
    for item in manifest["files"]:
        shutil.copy2(backup_dir / "files" / item["name"], storage_root / item["name"])
    restored = {
        "database": target_db,
        "storage_root": str(storage_root),
        "files": len(manifest["files"]),
        "row_counts": manifest["row_counts"],
        "restored_at": datetime.now(UTC).isoformat(),
    }
    verify_target = dict(admin)
    verify_target["database"] = target_db
    for table, expected in manifest["row_counts"].items():
        actual = int(_psql(verify_target, f"SELECT count(*) FROM {table}") or 0)
        if actual != expected:
            raise SystemExit(f"恢复后 {table} 行数不一致：期望 {expected}，实际 {actual}")
    (backup_dir / "restore-report.json").write_text(
        json.dumps(restored, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(restored, ensure_ascii=False, indent=2))
    print("恢复完成，行数与文件摘要一致。请继续执行登录、检索、引用烟雾测试。")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["backup", "verify", "restore"])
    parser.add_argument("--out", default=str(ROOT / "var" / "backups"))
    parser.add_argument("--backup", default="")
    parser.add_argument("--target-db", default="")
    parser.add_argument("--storage-root", default="")
    args = parser.parse_args()
    if args.command == "backup":
        backup(Path(args.out))
    elif args.command == "verify":
        verify(Path(args.backup))
    else:
        if not args.backup or not args.target_db or not args.storage_root:
            raise SystemExit("restore 需要 --backup、--target-db、--storage-root")
        restore(Path(args.backup), args.target_db, Path(args.storage_root))


if __name__ == "__main__":
    main()
