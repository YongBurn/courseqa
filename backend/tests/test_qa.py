"""FR11–FR16：问答、拒答、历史、引用溯源、反馈与撤销。"""

from __future__ import annotations

import uuid

from tests.helpers import ask, create_indexed_course, new_session, setup_course


def _answer(client_factory, pdf_bytes, run_jobs):
    ctx = create_indexed_course(client_factory, pdf_bytes, run_jobs)
    session_id = new_session(ctx["student"], ctx["student_csrf"], ctx["course_id"])
    result = ask(
        ctx["student"],
        ctx["student_csrf"],
        session_id,
        "第三范式要求非主属性满足什么条件？",
        str(uuid.uuid4()),
    )
    assert result["status"] == 200, result
    return ctx, session_id, result["body"]["answer"]


def test_answered_question_has_valid_citations_and_pdf_link(client_factory, demo_pdf_bytes, run_jobs):
    ctx, _session_id, answer = _answer(client_factory, demo_pdf_bytes, run_jobs)
    assert answer["state"] == "answered"
    assert answer["content"]
    assert answer["citations"]
    citation = answer["citations"][0]
    assert citation["quote"]
    assert citation["page_no"] >= 1
    assert citation["source_url"].startswith("/api/v1/versions/")

    detail = ctx["student"].get(f"/api/v1/citations/{citation['citation_id']}")
    assert detail.status_code == 200
    assert detail.json()["citation"]["quote"] == citation["quote"]

    pdf = ctx["student"].get(f"/api/v1/versions/{ctx['version_id']}/file")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"].startswith("application/pdf")
    assert pdf.headers["cache-control"] == "no-store, private"
    assert "document-v1.pdf" in pdf.headers["content-disposition"]


def test_unanswerable_question_is_refused_not_failed(client_factory, demo_pdf_bytes, run_jobs):
    ctx = create_indexed_course(client_factory, demo_pdf_bytes, run_jobs)
    session_id = new_session(ctx["student"], ctx["student_csrf"], ctx["course_id"])
    result = ask(
        ctx["student"],
        ctx["student_csrf"],
        session_id,
        "如何用 Python 绘制折线图？",
        str(uuid.uuid4()),
    )
    answer = result["body"]["answer"]
    assert answer["state"] == "refused"
    assert answer["missing_information"]
    assert answer["citations"] == []


def test_no_published_index_returns_clear_error(client_factory):
    ctx = setup_course(client_factory)
    session_id = new_session(ctx["student"], ctx["student_csrf"], ctx["course_id"])
    result = ask(
        ctx["student"],
        ctx["student_csrf"],
        session_id,
        "什么是主键？",
        str(uuid.uuid4()),
    )
    assert result["status"] == 409
    assert result["body"]["code"] == "NO_PUBLISHED_INDEX"


def test_idempotency_key_returns_same_answer(client_factory, demo_pdf_bytes, run_jobs):
    ctx, session_id, _answer_body = _answer(client_factory, demo_pdf_bytes, run_jobs)
    key = str(uuid.uuid4())
    first = ask(ctx["student"], ctx["student_csrf"], session_id, "什么是主键？", key)
    second = ask(ctx["student"], ctx["student_csrf"], session_id, "什么是主键？", key)
    assert first["status"] == second["status"] == 200
    assert first["body"]["answer"]["message_id"] == second["body"]["answer"]["message_id"]
    messages = ctx["student"].get(f"/api/v1/sessions/{session_id}/messages").json()["items"]
    assert len([item for item in messages if item["role"] == "assistant"]) == 2


def test_missing_idempotency_key_is_rejected(client_factory, demo_pdf_bytes, run_jobs):
    ctx, session_id, _ = _answer(client_factory, demo_pdf_bytes, run_jobs)
    response = ctx["student"].post(
        f"/api/v1/sessions/{session_id}/messages",
        json={"question": "什么是主键？"},
        headers={"X-CSRF-Token": ctx["student_csrf"]},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_IDEMPOTENCY"


def test_session_and_citation_are_owner_scoped(client_factory, demo_pdf_bytes, run_jobs):
    ctx, session_id, answer = _answer(client_factory, demo_pdf_bytes, run_jobs)
    assert ctx["other"].get(f"/api/v1/sessions/{session_id}/messages").status_code == 404
    citation_id = answer["citations"][0]["citation_id"]
    assert ctx["other"].get(f"/api/v1/citations/{citation_id}").status_code == 404
    # 课程教师可在授权范围内查看引用。
    assert ctx["teacher"].get(f"/api/v1/citations/{citation_id}").status_code == 200


def test_history_and_soft_delete(client_factory, demo_pdf_bytes, run_jobs):
    ctx, session_id, _ = _answer(client_factory, demo_pdf_bytes, run_jobs)
    messages = ctx["student"].get(f"/api/v1/sessions/{session_id}/messages").json()["items"]
    assert [item["role"] for item in messages] == ["user", "assistant"]
    sessions = ctx["student"].get(f"/api/v1/courses/{ctx['course_id']}/sessions").json()["items"]
    assert [item["session_id"] for item in sessions] == [session_id]
    deleted = ctx["student"].delete(
        f"/api/v1/sessions/{session_id}", headers={"X-CSRF-Token": ctx["student_csrf"]}
    )
    assert deleted.status_code == 200
    assert ctx["student"].get(f"/api/v1/sessions/{session_id}/messages").status_code == 404
    assert ctx["student"].get(f"/api/v1/courses/{ctx['course_id']}/sessions").json()["items"] == []


def test_feedback_upsert_and_teacher_handling(client_factory, demo_pdf_bytes, run_jobs):
    ctx, _, answer = _answer(client_factory, demo_pdf_bytes, run_jobs)
    message_id = answer["message_id"]
    created = ctx["student"].put(
        f"/api/v1/messages/{message_id}/feedback",
        json={"rating": "helpful", "reason_category": "other", "comment": "有帮助"},
        headers={"X-CSRF-Token": ctx["student_csrf"]},
    )
    assert created.status_code == 200
    feedback_id = created.json()["feedback"]["feedback_id"]
    updated = ctx["student"].put(
        f"/api/v1/messages/{message_id}/feedback",
        json={"rating": "problem", "reason_category": "citation_unsupported", "comment": "引用不支持结论"},
        headers={"X-CSRF-Token": ctx["student_csrf"]},
    )
    assert updated.status_code == 200
    assert updated.json()["feedback"]["feedback_id"] == feedback_id
    assert updated.json()["feedback"]["status"] == "open"

    listing = ctx["teacher"].get(f"/api/v1/courses/{ctx['course_id']}/feedback")
    assert listing.status_code == 200
    items = listing.json()["items"]
    assert len(items) == 1
    assert items[0]["rating"] == "problem"
    assert items[0]["question"]
    assert items[0]["student"]["username"] == "student1"

    handled = ctx["teacher"].patch(
        f"/api/v1/feedback/{feedback_id}",
        json={"status": "resolved", "handled_note": "已核对引用"},
        headers={"X-CSRF-Token": ctx["teacher_csrf"]},
    )
    assert handled.status_code == 200
    assert handled.json()["status"] == "resolved"


def test_revoke_hides_history_and_blocks_citation(client_factory, demo_pdf_bytes, run_jobs):
    ctx, session_id, answer = _answer(client_factory, demo_pdf_bytes, run_jobs)
    citation_id = answer["citations"][0]["citation_id"]
    revoke = ctx["teacher"].post(
        f"/api/v1/documents/{ctx['document_id']}/revoke",
        headers={"X-CSRF-Token": ctx["teacher_csrf"]},
    )
    assert revoke.status_code == 200
    assert ctx["student"].get(f"/api/v1/citations/{citation_id}").status_code == 410
    messages = ctx["student"].get(f"/api/v1/sessions/{session_id}/messages").json()["items"]
    assistant = next(item for item in messages if item["role"] == "assistant")
    assert assistant["redacted"] is True
    assert assistant["citations"] == []
    assert "撤销" in assistant["content"]
    new = ask(
        ctx["student"],
        ctx["student_csrf"],
        session_id,
        "第三范式是什么？",
        str(uuid.uuid4()),
    )
    assert new["body"]["answer"]["state"] == "refused"


def test_feedback_on_refused_answer_is_rejected(client_factory, demo_pdf_bytes, run_jobs):
    ctx = create_indexed_course(client_factory, demo_pdf_bytes, run_jobs)
    session_id = new_session(ctx["student"], ctx["student_csrf"], ctx["course_id"])
    refused = ask(
        ctx["student"],
        ctx["student_csrf"],
        session_id,
        "如何用 Python 绘制折线图？",
        str(uuid.uuid4()),
    )["body"]["answer"]
    response = ctx["student"].put(
        f"/api/v1/messages/{refused['message_id']}/feedback",
        json={"rating": "helpful", "reason_category": "other", "comment": ""},
        headers={"X-CSRF-Token": ctx["student_csrf"]},
    )
    assert response.status_code == 403
