"""5 并发轻量负载测试：普通课程接口与端到端问答。

仅用于本机原型验证，不是生产压测。结果写入 var/load/<run_id>.json，
报告中必须同时记录硬件、模型替身、语料规模与超时/错误数。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8000"
PASSWORD = "Load-pass-2026"
QUESTION = "第三范式要求非主属性满足什么条件？"


def p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round(0.95 * (len(ordered) - 1))))
    return ordered[index]


async def login(client: httpx.AsyncClient, username: str, password: str) -> str:
    response = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
    response.raise_for_status()
    return response.json()["csrf_token"]


async def prepare(admin: httpx.AsyncClient, admin_csrf: str, course_id: str, count: int) -> list[str]:
    ses = []
    for index in range(1, count + 1):
        username = f"loadtest_{index}"
        await admin.post(
            "/api/v1/admin/users",
            json={
                "username": username,
                "password": PASSWORD,
                "display_name": f"压测用户{index}",
                "role": "student",
            },
            headers={"X-CSRF-Token": admin_csrf},
        )
        await admin.post(
            f"/api/v1/courses/{course_id}/members",
            json={"username": username, "role": "student"},
            headers={"X-CSRF-Token": admin_csrf},
        )
        client = httpx.AsyncClient(base_url=BASE, timeout=60.0)
        csrf = await login(client, username, PASSWORD)
        session = await client.post(
            f"/api/v1/courses/{course_id}/sessions",
            json={"title": "负载测试"},
            headers={"X-CSRF-Token": csrf},
        )
        session.raise_for_status()
        ses.append((client, csrf, session.json()["session"]["session_id"]))
    return ses


async def worker(index: int, client, csrf, session_id, iterations: int, ordinary: list[float], qa: list[float], errors: list[str]):
    for _ in range(iterations):
        started = time.perf_counter()
        try:
            response = await client.get("/api/v1/courses")
            ordinary.append((time.perf_counter() - started) * 1000)
            if response.status_code != 200:
                errors.append(f"courses:{response.status_code}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"courses:{type(exc).__name__}")
        started = time.perf_counter()
        try:
            response = await client.post(
                f"/api/v1/sessions/{session_id}/messages",
                json={"question": QUESTION},
                headers={"X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())},
            )
            qa.append((time.perf_counter() - started) * 1000)
            if response.status_code != 200:
                errors.append(f"qa:{response.status_code}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"qa:{type(exc).__name__}")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--concurrency", type=int, default=5)
    parser.add_argument("--iterations", type=int, default=8)
    args = parser.parse_args()
    async with httpx.AsyncClient(base_url=BASE, timeout=60.0) as admin:
        admin_csrf = await login(admin, "admin", "Admin-pass-2026")
        # 管理员不默认拥有课程内容访问权；用演示教师取得课程编号。
        teacher = httpx.AsyncClient(base_url=BASE, timeout=60.0)
        await login(teacher, "teacher_demo", "Demo-pass-2026")
        course_id = (await teacher.get("/api/v1/courses")).json()["items"][0]["id"]
        workers = await prepare(admin, admin_csrf, course_id, args.concurrency)
        ordinary: list[float] = []
        qa: list[float] = []
        errors: list[str] = []
        started_at = time.perf_counter()
        await asyncio.gather(
            *[
                worker(index, client, csrf, session_id, args.iterations, ordinary, qa, errors)
                for index, (client, csrf, session_id) in enumerate(workers)
            ]
        )
        total = time.perf_counter() - started_at
        for client, _, _ in workers:
            await client.aclose()
        await teacher.aclose()
    summary = {
        "run_id": f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}",
        "concurrency": args.concurrency,
        "iterations_per_worker": args.iterations,
        "total_seconds": round(total, 2),
        "ordinary": {
            "count": len(ordinary),
            "p50_ms": round(statistics.median(ordinary), 1) if ordinary else 0,
            "p95_ms": round(p95(ordinary), 1),
            "max_ms": round(max(ordinary), 1) if ordinary else 0,
        },
        "qa": {
            "count": len(qa),
            "p50_ms": round(statistics.median(qa), 1) if qa else 0,
            "p95_ms": round(p95(qa), 1),
            "max_ms": round(max(qa), 1) if qa else 0,
        },
        "errors": errors,
        "note": "本机原型验证；嵌入为 512 维词项哈希替身，生成为抽取式替身，不代表真实模型性能。",
    }
    output = Path(__file__).resolve().parents[1] / "var" / "load"
    output.mkdir(parents=True, exist_ok=True)
    (output / f"{summary['run_id']}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
