"""测试用场景搭建：课程、成员、上传、索引发布。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import create_course, create_user, headers, login


def setup_course(client_factory):
    admin = client_factory()
    admin_csrf = login(admin, "admin", "Admin-pass-2026")
    teacher_id = create_user(admin, admin_csrf, "teacher1")
    student_id = create_user(admin, admin_csrf, "student1", role="student")
    other_id = create_user(admin, admin_csrf, "student2", role="student")
    course_id = create_course(admin, admin_csrf, teacher_id)
    teacher = client_factory()
    teacher_csrf = login(teacher, "teacher1", "User-pass-2026")
    teacher.post(
        f"/api/v1/courses/{course_id}/members",
        json={"user_id": student_id, "role": "student"},
        headers=headers(teacher_csrf),
    )
    student = client_factory()
    student_csrf = login(student, "student1", "User-pass-2026")
    other = client_factory()
    login(other, "student2", "User-pass-2026")
    return {
        "admin": admin,
        "admin_csrf": admin_csrf,
        "teacher": teacher,
        "teacher_csrf": teacher_csrf,
        "teacher_id": teacher_id,
        "student": student,
        "student_csrf": student_csrf,
        "student_id": student_id,
        "other": other,
        "other_id": other_id,
        "course_id": course_id,
    }


def create_indexed_course(client_factory, pdf_bytes: bytes, run_jobs, *, title: str = "合成讲义"):
    ctx = setup_course(client_factory)
    teacher = ctx["teacher"]
    csrf = ctx["teacher_csrf"]
    course = ctx["course_id"]
    document = teacher.post(
        f"/api/v1/courses/{course}/documents",
        json={
            "title": title,
            "source": "项目自编合成语料",
            "authorization_basis": "测试授权",
            "external_processing_allowed": False,
        },
        headers=headers(csrf),
    )
    assert document.status_code == 201, document.text
    document_id = document.json()["document"]["document_id"]
    upload = teacher.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("demo.pdf", pdf_bytes, "application/pdf")},
        headers=headers(csrf),
    )
    assert upload.status_code == 202, upload.text
    version_id = upload.json()["version"]["version_id"]
    run_jobs()
    index = teacher.post(
        f"/api/v1/courses/{course}/indexes",
        json={"version_ids": [version_id], "expected_active_index_id": None},
        headers=headers(csrf),
    )
    assert index.status_code == 202, index.text
    index_id = index.json()["index"]["index_id"]
    run_jobs()
    published = teacher.post(
        f"/api/v1/indexes/{index_id}/publish",
        json={"expected_active_index_id": None},
        headers=headers(csrf),
    )
    assert published.status_code == 200, published.text
    ctx.update(
        {
            "document_id": document_id,
            "version_id": version_id,
            "index_id": index_id,
        }
    )
    return ctx


def ask(client: TestClient, csrf: str, session_id: str, question: str, key: str) -> dict:
    response = client.post(
        f"/api/v1/sessions/{session_id}/messages",
        json={"question": question},
        headers={**headers(csrf), "Idempotency-Key": key},
    )
    return {"status": response.status_code, "body": response.json()}


def new_session(client: TestClient, csrf: str, course_id: str) -> str:
    response = client.post(
        f"/api/v1/courses/{course_id}/sessions",
        json={"title": "测试会话"},
        headers=headers(csrf),
    )
    assert response.status_code == 201, response.text
    return response.json()["session"]["session_id"]
