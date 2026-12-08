"""FR03/FR04/FR15：PDF 校验、上传、页级预览、原文件访问与撤销。"""

from __future__ import annotations

import pytest

from courseqa.domains.documents.pdf import validate_upload
from courseqa.errors import AppError
from tests.conftest import create_course, create_user, headers, login


def _setup(client_factory):
    admin = client_factory()
    admin_csrf = login(admin, "admin", "Admin-pass-2026")
    teacher = create_user(admin, admin_csrf, "teacher1")
    student = create_user(admin, admin_csrf, "student1", role="student")
    course = create_course(admin, admin_csrf, teacher)
    teacher_client = client_factory()
    teacher_csrf = login(teacher_client, "teacher1", "User-pass-2026")
    teacher_client.post(
        f"/api/v1/courses/{course}/members",
        json={"user_id": student, "role": "student"},
        headers=headers(teacher_csrf),
    )
    return admin, teacher_client, teacher_csrf, student, course


def _create_document(client, csrf, course) -> str:
    response = client.post(
        f"/api/v1/courses/{course}/documents",
        json={
            "title": "合成讲义",
            "source": "项目自编",
            "authorization_basis": "测试授权",
            "external_processing_allowed": False,
        },
        headers=headers(csrf),
    )
    assert response.status_code == 201, response.text
    return response.json()["document"]["document_id"]


def test_validate_upload_rejects_wrong_type_magic_and_size(demo_pdf_bytes):
    with pytest.raises(AppError) as error:
        validate_upload(
            filename="a.txt", content_type="text/plain", data=demo_pdf_bytes, max_bytes=10**9, max_pages=300
        )
    assert error.value.code == "UNSUPPORTED_PDF"
    with pytest.raises(AppError) as error:
        validate_upload(
            filename="a.pdf", content_type="application/pdf", data=b"not a pdf", max_bytes=10**9, max_pages=300
        )
    assert error.value.code == "INVALID_PDF"
    with pytest.raises(AppError) as error:
        validate_upload(
            filename="a.pdf", content_type="application/pdf", data=demo_pdf_bytes, max_bytes=10, max_pages=300
        )
    assert error.value.code == "UPLOAD_TOO_LARGE"
    with pytest.raises(AppError) as error:
        validate_upload(
            filename="a.pdf", content_type="application/pdf", data=demo_pdf_bytes, max_bytes=10**9, max_pages=0
        )
    assert error.value.code in {"TOO_MANY_PAGES", "INVALID_PDF"}


def test_teacher_upload_preview_and_student_access(client_factory, demo_pdf_bytes, run_jobs):
    _, teacher, csrf, _student, course = _setup(client_factory)
    document_id = _create_document(teacher, csrf, course)
    response = teacher.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("demo.pdf", demo_pdf_bytes, "application/pdf")},
        headers=headers(csrf),
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["duplicate"] is False
    version_id = body["version"]["version_id"]
    job_id = body["job"]["job_id"]

    run_jobs()
    job = teacher.get(f"/api/v1/jobs/{job_id}").json()["job"]
    assert job["status"] == "succeeded"

    versions = teacher.get(f"/api/v1/documents/{document_id}/versions").json()["items"]
    assert versions[0]["status"] == "ready"
    assert versions[0]["page_count"] == 1

    preview = teacher.get(f"/api/v1/versions/{version_id}/preview?page=1")
    assert preview.status_code == 200
    assert "关系模型" in preview.json()["page"]["text"]

    # 学生尚未获得发布版本，不能读取原文件与预览。
    student_client = client_factory()
    login(student_client, "student1", "User-pass-2026")
    assert student_client.get(f"/api/v1/versions/{version_id}/file").status_code == 404
    assert student_client.get(f"/api/v1/versions/{version_id}/preview").status_code == 403

    # 重复上传同一摘要返回已有版本，不创建新版本。
    duplicate = teacher.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("demo.pdf", demo_pdf_bytes, "application/pdf")},
        headers=headers(csrf),
    )
    assert duplicate.status_code == 202
    assert duplicate.json()["duplicate"] is True
    assert duplicate.json()["version"]["version_id"] == version_id


def test_student_cannot_upload_or_revoke(client_factory, demo_pdf_bytes, run_jobs):
    _, teacher, teacher_csrf, _student, course = _setup(client_factory)
    document_id = _create_document(teacher, teacher_csrf, course)
    teacher.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("demo.pdf", demo_pdf_bytes, "application/pdf")},
        headers=headers(teacher_csrf),
    )
    run_jobs()
    student_client = client_factory()
    student_csrf = login(student_client, "student1", "User-pass-2026")
    assert student_client.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("demo.pdf", demo_pdf_bytes, "application/pdf")},
        headers=headers(student_csrf),
    ).status_code == 403
    assert student_client.post(
        f"/api/v1/documents/{document_id}/revoke", headers=headers(student_csrf)
    ).status_code == 403


def test_revoke_blocks_preview_and_file(client_factory, demo_pdf_bytes, run_jobs):
    _, teacher, csrf, _student, course = _setup(client_factory)
    document_id = _create_document(teacher, csrf, course)
    uploaded = teacher.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("demo.pdf", demo_pdf_bytes, "application/pdf")},
        headers=headers(csrf),
    ).json()
    run_jobs()
    version_id = uploaded["version"]["version_id"]
    response = teacher.post(f"/api/v1/documents/{document_id}/revoke", headers=headers(csrf))
    assert response.status_code == 200
    assert response.json()["affected_versions"] == 1
    assert teacher.get(f"/api/v1/versions/{version_id}/preview").status_code == 404
    assert teacher.get(f"/api/v1/versions/{version_id}/file").status_code == 404

def test_batch_upload_creates_independent_documents(client_factory, demo_pdf_bytes, run_jobs):
    _, teacher, csrf, _student, course = _setup(client_factory)
    response = teacher.post(
        f"/api/v1/courses/{course}/documents/batch",
        files=[
            ("files", ("part-a.pdf", demo_pdf_bytes, "application/pdf")),
            ("files", ("part-b.pdf", demo_pdf_bytes, "application/pdf")),
        ],
        data={
            "title_prefix": "教材分册",
            "source": "项目自编",
            "authorization_basis": "测试授权",
            "external_processing_allowed": "false",
        },
        headers=headers(csrf),
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["accepted"] == 2 and body["failed"] == 0
    assert {item["document"]["title"] for item in body["items"]} == {
        "教材分册 part-a",
        "教材分册 part-b",
    }
    run_jobs()
    for item in body["items"]:
        job = teacher.get(f"/api/v1/jobs/{item['job']['job_id']}").json()["job"]
        assert job["status"] == "succeeded"
    documents = teacher.get(f"/api/v1/courses/{course}/documents").json()["items"]
    assert len(documents) == 2


def test_batch_upload_rejects_bad_file_without_losing_good_one(
    client_factory, demo_pdf_bytes, run_jobs
):
    _, teacher, csrf, _, course = _setup(client_factory)
    response = teacher.post(
        f"/api/v1/courses/{course}/documents/batch",
        files=[
            ("files", ("good.pdf", demo_pdf_bytes, "application/pdf")),
            ("files", ("bad.txt", b"not a pdf", "text/plain")),
        ],
        data={
            "title_prefix": "批量",
            "source": "项目自编",
            "authorization_basis": "测试授权",
        },
        headers=headers(csrf),
    )
    assert response.status_code == 202
    body = response.json()
    assert body["accepted"] == 1 and body["failed"] == 1
    assert body["items"][1]["error"]["code"] == "UNSUPPORTED_PDF"

def test_revoke_cancels_queued_import_job(client_factory, demo_pdf_bytes, run_jobs):
    _, teacher, csrf, _, course = _setup(client_factory)
    document_id = _create_document(teacher, csrf, course)
    upload = teacher.post(
        f"/api/v1/documents/{document_id}/versions",
        files={"file": ("demo.pdf", demo_pdf_bytes, "application/pdf")},
        headers=headers(csrf),
    ).json()
    job_id = upload["job"]["job_id"]
    response = teacher.post(f"/api/v1/documents/{document_id}/revoke", headers=headers(csrf))
    assert response.status_code == 200
    job = teacher.get(f"/api/v1/jobs/{job_id}").json()["job"]
    assert job["status"] == "cancelled"
    assert job["error_code"] == "DOCUMENT_REVOKED"
    versions = teacher.get(f"/api/v1/documents/{document_id}/versions").json()["items"]
    assert versions[0]["status"] == "revoked"
    run_jobs()
    assert teacher.get(f"/api/v1/jobs/{job_id}").json()["job"]["status"] == "cancelled"
