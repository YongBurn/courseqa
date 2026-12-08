"""本机开发用：初始化并启动便携版 PostgreSQL（不触碰系统服务）。

用法（项目根目录）：
    python scripts/setup_local_pg.py setup      # initdb + start + 创建应用库/测试库
    python scripts/setup_local_pg.py init
    python scripts/setup_local_pg.py start
    python scripts/setup_local_pg.py stop
    python scripts/setup_local_pg.py status

数据目录为 var/pgdata，只监听 127.0.0.1:5433，可随时删除重建。
Windows 中文系统下 initdb 的 UTF8 后置初始化可能因本地化消息编码失败，
因此集群以 SQL_ASCII 初始化，再用 template0 创建 UTF8 应用数据库。
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import time
from pathlib import Path

with contextlib.suppress(AttributeError, OSError):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
PGBIN = ROOT / ".tools" / "pgsql" / "bin"
PGDATA = ROOT / "var" / "pgdata"
PGLOG = ROOT / "var" / "pglog.txt"
PORT = 5433
SUPERUSER = "postgres"
APP_USER = "courseqa"
APP_PASSWORD = "change-me-local"
APP_DB = "courseqa"
TEST_DB = "courseqa_test"


def clean_env() -> dict[str, str]:
    env = {
        "PATH": str(PGBIN) + os.pathsep + r"C:\Windows\System32",
        "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
        "windir": os.environ.get("windir", r"C:\Windows"),
        "TEMP": os.environ.get("TEMP", r"C:\Windows\Temp"),
        "TMP": os.environ.get("TMP", r"C:\Windows\Temp"),
        "PGBIN": str(PGBIN),
        "PGDATA": str(PGDATA),
        "PGPORT": str(PORT),
        "PGHOST": "127.0.0.1",
        "LC_ALL": "C",
        "LC_MESSAGES": "C",
    }
    return env


def run(args: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=clean_env(),
        **kw,
    )


def init() -> None:
    if not (PGBIN / "initdb.exe").exists():
        raise SystemExit(f"未找到便携版 PostgreSQL：{PGBIN}")
    if PGDATA.exists():
        print("PGDATA_EXISTS")
        return
    PGDATA.parent.mkdir(parents=True, exist_ok=True)
    result = run(
        [
            str(PGBIN / "initdb.exe"),
            "-D",
            str(PGDATA),
            "-U",
            SUPERUSER,
            "-A",
            "trust",
            "-E",
            "SQL_ASCII",
            "--no-locale",
        ]
    )
    print(result.stdout[-2000:])
    print(result.stderr[-2000:])
    if result.returncode != 0:
        sys.exit(result.returncode)
    print("INITIALIZED")


def start() -> None:
    if not PGDATA.exists():
        raise SystemExit("PGDATA 不存在，请先执行 init 或 setup。")
    PGLOG.parent.mkdir(parents=True, exist_ok=True)
    result = run(
        [
            str(PGBIN / "pg_ctl.exe"),
            "-D",
            str(PGDATA),
            "-l",
            str(PGLOG),
            "-o",
            f"-p {PORT} -c listen_addresses=127.0.0.1",
            "start",
        ]
    )
    if result.returncode != 0 and "restricted token" in (result.stderr + result.stdout):
        # 受限令牌环境（如桌面沙箱）无法用 pg_ctl 派生子进程，直接前台启动后脱离。
        print("pg_ctl 受限，改用 postgres.exe 直接启动。")
        log = open(PGLOG, "a", encoding="utf-8")  # noqa: SIM115
        subprocess.Popen(
            [
                str(PGBIN / "postgres.exe"),
                "-D",
                str(PGDATA),
                "-p",
                str(PORT),
                "-c",
                "listen_addresses=127.0.0.1",
            ],
            stdout=log,
            stderr=log,
            env=clean_env(),
        )
        time.sleep(2)
    wait_ready()
    print("STARTED")


def stop() -> None:
    result = run([str(PGBIN / "pg_ctl.exe"), "-D", str(PGDATA), "stop", "-m", "fast"])
    print(result.stdout[-500:], result.stderr[-500:])
    if result.returncode != 0:
        print("若进程由 postgres.exe 直接启动，请在任务管理器结束 postgres 进程。")
    sys.exit(result.returncode)


def psql(sql: str, db: str = "postgres") -> subprocess.CompletedProcess[str]:
    return run(
        [
            str(PGBIN / "psql.exe"),
            "-h",
            "127.0.0.1",
            "-p",
            str(PORT),
            "-U",
            SUPERUSER,
            "-d",
            db,
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            sql,
        ]
    )


def createdb() -> None:
    result = psql(f"CREATE ROLE {APP_USER} LOGIN PASSWORD '{APP_PASSWORD}'")
    if result.returncode != 0 and "already exists" not in result.stderr:
        print(result.stderr)
        sys.exit(result.returncode)
    for name in (APP_DB, TEST_DB):
        result = psql(
            f"CREATE DATABASE {name} OWNER {APP_USER} TEMPLATE template0 "
            "ENCODING 'UTF8' LC_COLLATE 'C' LC_CTYPE 'C'"
        )
        if result.returncode != 0 and "already exists" not in result.stderr:
            print(result.stderr)
            sys.exit(result.returncode)
    print("DB_READY")
    print(f"应用库：postgresql+asyncpg://{APP_USER}:{APP_PASSWORD}@127.0.0.1:{PORT}/{APP_DB}")
    print(f"测试库：postgresql+asyncpg://{APP_USER}:{APP_PASSWORD}@127.0.0.1:{PORT}/{TEST_DB}")


def status() -> None:
    result = psql("SELECT version()")
    print("RUNNING" if result.returncode == 0 else "STOPPED")
    if result.returncode == 0:
        lines = result.stdout.splitlines()
        print(lines[2] if len(lines) > 2 else result.stdout)


def wait_ready(seconds: int = 30) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if psql("SELECT 1").returncode == 0:
            print("READY")
            return
        time.sleep(1)
    print("NOT_READY")
    sys.exit(1)


def setup() -> None:
    init()
    start()
    createdb()


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "status"
    actions = {
        "init": init,
        "start": start,
        "stop": stop,
        "createdb": createdb,
        "status": status,
        "wait": wait_ready,
        "setup": setup,
    }
    if command not in actions:
        raise SystemExit(f"未知命令：{command}")
    actions[command]()
