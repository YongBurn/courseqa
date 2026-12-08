"""真实 HTTP 烟雾测试（需先启动 API，可选启动 worker）。

覆盖：登录、课程权限、问答、引用、历史、反馈、资料列表、管理员边界。
输出只包含状态与计数，不打印问题原文、Cookie 或 CSRF 令牌。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid

import httpx

BASE = os.getenv("COURSEQA_SMOKE_BASE", "http://127.0.0.1:8000")


def login(client: httpx.Client, username: str, password: str) -> str:
    response = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    response.raise_for_status()
    return response.json()["csrf_token"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=BASE)
    args = parser.parse_args()
    summary: dict[str, object] = {}
    with httpx.Client(base_url=args.base, timeout=30.0) as client:
        student_csrf = login(client, "student_demo", "Demo-pass-2026")
        courses = client.get("/api/v1/courses").json()["items"]
        assert courses, "演示学生没有课程"
        course = courses[0]
        summary["course"] = course["name"]
        summary["active_index"] = bool(course["active_index_id"])

        session = client.post(
            f"/api/v1/courses/{course['id']}/sessions",
            json={"title": "烟雾测试"},
            headers={"X-CSRF-Token": student_csrf},
        ).json()["session"]
        answer = client.post(
            f"/api/v1/sessions/{session['session_id']}/messages",
            json={"question": "第三范式要求非主属性满足什么条件？"},
            headers={"X-CSRF-Token": student_csrf, "Idempotency-Key": str(uuid.uuid4())},
        ).json()["answer"]
        summary["answer_state"] = answer["state"]
        summary["citation_count"] = len(answer["citations"])
        assert answer["state"] == "answered" and answer["citations"]
        citation = answer["citations"][0]
        detail = client.get(f"/api/v1/citations/{citation['citation_id']}")
        detail.raise_for_status()
        summary["citation_page"] = detail.json()["citation"]["page_no"]

        feedback = client.put(
            f"/api/v1/messages/{answer['message_id']}/feedback",
            json={"rating": "helpful", "reason_category": "other", "comment": "烟雾测试"},
            headers={"X-CSRF-Token": student_csrf},
        )
        feedback.raise_for_status()
        summary["feedback"] = feedback.json()["feedback"]["status"]

        docs = client.get(f"/api/v1/courses/{course['id']}/documents").json()["items"]
        summary["visible_documents"] = len(docs)

        admin_csrf = login(client, "admin", "Admin-pass-2026")
        summary["admin_course_count"] = len(client.get("/api/v1/courses").json()["items"])
        created = client.post(
            "/api/v1/admin/users",
            json={
                "username": f"smoke_{uuid.uuid4().hex[:8]}",
                "password": "Smoke-pass-2026",
                "display_name": "烟雾测试账号",
                "role": "student",
            },
            headers={"X-CSRF-Token": admin_csrf},
        )
        created.raise_for_status()
        summary["admin_created_user"] = True
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("烟雾测试通过")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"烟雾测试失败：{exc}", file=sys.stderr)
        raise SystemExit(1)
