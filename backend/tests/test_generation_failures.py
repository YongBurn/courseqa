"""FR13：证据外发许可、模型故障与引用校验失败分类。"""

from __future__ import annotations

import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

from courseqa.domains.qa.providers import Claim, GeneratedAnswer
from tests.conftest import login
from tests.helpers import ask, create_indexed_course, new_session


def test_external_endpoint_blocks_unauthorized_evidence(client_factory, client_with, demo_pdf_bytes, run_jobs):
    ctx = create_indexed_course(client_factory, demo_pdf_bytes, run_jobs)
    external = client_with(model_endpoint_mode="external")
    csrf = login(external, "student1", "User-pass-2026")
    session_id = new_session(external, csrf, ctx["course_id"])
    result = ask(external, csrf, session_id, "第三范式是什么？", str(uuid.uuid4()))
    assert result["status"] == 409
    assert result["body"]["code"] == "EXTERNAL_PROCESSING_DENIED"
    messages = external.get(f"/api/v1/sessions/{session_id}/messages").json()["items"]
    failed = next(item for item in messages if item["role"] == "assistant")
    assert failed["state"] == "failed"
    assert failed["error_code"] == "EXTERNAL_PROCESSING_DENIED"


def test_model_endpoint_failure_is_failed_not_refused(client_factory, client_with, demo_pdf_bytes, run_jobs):
    ctx = create_indexed_course(client_factory, demo_pdf_bytes, run_jobs)

    class FailingHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"boom"}')

        def log_message(self, format, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), FailingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        broken = client_with(
            generation_backend="openai",
            generation_endpoint=f"http://127.0.0.1:{port}/v1",
            generation_model="test-model",
            generation_api_key="",
            request_timeout_seconds=3,
        )
        csrf = login(broken, "student1", "User-pass-2026")
        session_id = new_session(broken, csrf, ctx["course_id"])
        result = ask(broken, csrf, session_id, "第三范式是什么？", str(uuid.uuid4()))
        assert result["status"] == 502
        assert result["body"]["code"] == "MODEL_FAILED"
        messages = broken.get(f"/api/v1/sessions/{session_id}/messages").json()["items"]
        failed = next(item for item in messages if item["role"] == "assistant")
        assert failed["state"] == "failed"
        assert failed["error_code"] == "MODEL_FAILED"
    finally:
        server.shutdown()
        server.server_close()


class _ForgedCitationProvider:
    name = "test-forged"
    model = "test-forged"

    async def generate(self, question, evidence):
        return GeneratedAnswer(
            status="answered",
            claims=[Claim(text="伪造引用的断言", evidence_ids=["E99"])],
        )


def test_forged_citation_is_rejected_and_recorded(
    client_factory, demo_pdf_bytes, run_jobs, monkeypatch
):
    ctx = create_indexed_course(client_factory, demo_pdf_bytes, run_jobs)
    monkeypatch.setattr(
        "courseqa.domains.qa.service.get_provider",
        lambda settings: _ForgedCitationProvider(),
    )
    session_id = new_session(ctx["student"], ctx["student_csrf"], ctx["course_id"])
    result = ask(
        ctx["student"], ctx["student_csrf"], session_id, "第三范式是什么？", str(uuid.uuid4())
    )
    assert result["status"] == 502
    assert result["body"]["code"] == "INVALID_CITATION"
    messages = ctx["student"].get(f"/api/v1/sessions/{session_id}/messages").json()["items"]
    failed = next(item for item in messages if item["role"] == "assistant")
    assert failed["state"] == "failed"
    assert failed["citations"] == []
    assert failed["error_code"] == "INVALID_CITATION"
