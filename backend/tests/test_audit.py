"""FR17：关键动作审计、脱敏与读取权限。"""

from __future__ import annotations

import uuid

from tests.helpers import ask, create_indexed_course, new_session


def test_audit_records_key_actions_without_question_text(client_factory, demo_pdf_bytes, run_jobs):
    ctx = create_indexed_course(client_factory, demo_pdf_bytes, run_jobs)
    session_id = new_session(ctx["student"], ctx["student_csrf"], ctx["course_id"])
    question = "第三范式非常独特的审计测试问题"
    ask(ctx["student"], ctx["student_csrf"], session_id, question, str(uuid.uuid4()))

    response = ctx["teacher"].get(f"/api/v1/courses/{ctx['course_id']}/audit")
    assert response.status_code == 200
    items = response.json()["items"]
    actions = {item["action"] for item in items}
    assert {"document_created", "version_uploaded", "index_created", "index_published"} <= actions
    serialized = str(items)
    assert question not in serialized
    for item in items:
        assert item["request_id"]
        assert "password" not in str(item["detail"]).lower()
        assert "token" not in str(item["detail"]).lower()


def test_audit_is_teacher_only(client_factory, demo_pdf_bytes, run_jobs):
    ctx = create_indexed_course(client_factory, demo_pdf_bytes, run_jobs)
    assert ctx["student"].get(f"/api/v1/courses/{ctx['course_id']}/audit").status_code == 403
    assert ctx["other"].get(f"/api/v1/courses/{ctx['course_id']}/audit").status_code == 404
    assert ctx["admin"].get(f"/api/v1/courses/{ctx['course_id']}/audit").status_code == 404
