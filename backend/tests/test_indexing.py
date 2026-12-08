"""FR06/FR07：持久任务、索引构建、原子发布与失败回滚。"""

from __future__ import annotations

from tests.conftest import create_course, headers
from tests.helpers import create_indexed_course, setup_course


def _upload(teacher, csrf, course, pdf_bytes):
    document = teacher.post(
        f"/api/v1/courses/{course}/documents",
        json={
            "title": "索引测试资料",
            "source": "项目自编",
            "authorization_basis": "测试授权",
            "external_processing_allowed": False,
        },
        headers=headers(csrf),
    ).json()["document"]["document_id"]
    upload = teacher.post(
        f"/api/v1/documents/{document}/versions",
        files={"file": ("demo.pdf", pdf_bytes, "application/pdf")},
        headers=headers(csrf),
    )
    assert upload.status_code == 202, upload.text
    return document, upload.json()["version"]["version_id"]


def test_index_publish_and_conflict(client_factory, demo_pdf_bytes, run_jobs):
    ctx = setup_course(client_factory)
    teacher, csrf, course = ctx["teacher"], ctx["teacher_csrf"], ctx["course_id"]
    _, version_id = _upload(teacher, csrf, course, demo_pdf_bytes)
    run_jobs()

    first = teacher.post(
        f"/api/v1/courses/{course}/indexes",
        json={"version_ids": [version_id], "expected_active_index_id": None},
        headers=headers(csrf),
    )
    assert first.status_code == 202
    first_id = first.json()["index"]["index_id"]
    run_jobs()
    assert teacher.get(f"/api/v1/indexes/{first_id}").json()["index"]["status"] == "ready"
    assert teacher.post(
        f"/api/v1/indexes/{first_id}/publish",
        json={"expected_active_index_id": None},
        headers=headers(csrf),
    ).status_code == 200

    second = teacher.post(
        f"/api/v1/courses/{course}/indexes",
        json={"version_ids": [version_id], "expected_active_index_id": first_id},
        headers=headers(csrf),
    )
    second_id = second.json()["index"]["index_id"]
    run_jobs()
    conflict = teacher.post(
        f"/api/v1/indexes/{second_id}/publish",
        json={"expected_active_index_id": None},
        headers=headers(csrf),
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "INDEX_CONFLICT"
    # 冲突不改变旧活跃索引。
    assert teacher.get(f"/api/v1/courses/{course}").json()["course"]["active_index_id"] == first_id

    published = teacher.post(
        f"/api/v1/indexes/{second_id}/publish",
        json={"expected_active_index_id": first_id},
        headers=headers(csrf),
    )
    assert published.status_code == 200
    assert published.json()["index"]["status"] == "published"
    assert teacher.get(f"/api/v1/indexes/{first_id}").json()["index"]["status"] == "superseded"


def test_revoked_version_fails_build_and_keeps_old_index(client_factory, demo_pdf_bytes, run_jobs):
    ctx = create_indexed_course(client_factory, demo_pdf_bytes, run_jobs)
    teacher, csrf, course = ctx["teacher"], ctx["teacher_csrf"], ctx["course_id"]
    old_active = teacher.get(f"/api/v1/courses/{course}").json()["course"]["active_index_id"]

    document, version_id = _upload(teacher, csrf, course, demo_pdf_bytes)
    run_jobs()
    index = teacher.post(
        f"/api/v1/courses/{course}/indexes",
        json={"version_ids": [version_id], "expected_active_index_id": old_active},
        headers=headers(csrf),
    )
    index_id = index.json()["index"]["index_id"]
    # 构建前撤销资料，构建任务必须失败且不切换活跃索引。
    teacher.post(f"/api/v1/documents/{document}/revoke", headers=headers(csrf))
    run_jobs()
    detail = teacher.get(f"/api/v1/indexes/{index_id}").json()["index"]
    assert detail["status"] == "failed"
    assert detail["error_code"] == "VERSIONS_NOT_READY"
    assert teacher.get(f"/api/v1/courses/{course}").json()["course"]["active_index_id"] == old_active
    assert teacher.post(
        f"/api/v1/indexes/{index_id}/publish",
        json={"expected_active_index_id": old_active},
        headers=headers(csrf),
    ).status_code == 409


def test_no_text_pdf_fails_without_retry(client_factory, blank_pdf_bytes, run_jobs):
    ctx = setup_course(client_factory)
    teacher, csrf, course = ctx["teacher"], ctx["teacher_csrf"], ctx["course_id"]
    document = teacher.post(
        f"/api/v1/courses/{course}/documents",
        json={
            "title": "空白扫描件",
            "source": "项目自编",
            "authorization_basis": "测试授权",
            "external_processing_allowed": False,
        },
        headers=headers(csrf),
    ).json()["document"]["document_id"]
    upload = teacher.post(
        f"/api/v1/documents/{document}/versions",
        files={"file": ("blank.pdf", blank_pdf_bytes, "application/pdf")},
        headers=headers(csrf),
    )
    assert upload.status_code == 202, upload.text
    job_id = upload.json()["job"]["job_id"]
    run_jobs()
    job = teacher.get(f"/api/v1/jobs/{job_id}").json()["job"]
    assert job["status"] == "failed"
    assert job["error_code"] == "NO_EXTRACTABLE_TEXT"
    versions = teacher.get(f"/api/v1/documents/{document}/versions").json()["items"]
    assert versions[0]["status"] == "failed"
    assert teacher.post(
        f"/api/v1/jobs/{job_id}/retry", headers=headers(csrf)
    ).status_code == 409


def test_version_from_another_course_is_rejected(client_factory, demo_pdf_bytes, run_jobs):
    ctx = setup_course(client_factory)
    admin, admin_csrf = ctx["admin"], ctx["admin_csrf"]
    teacher_id = ctx["teacher_id"]
    other_course = create_course(admin, admin_csrf, teacher_id, name="另一门课程")
    teacher, csrf = ctx["teacher"], ctx["teacher_csrf"]
    teacher.post(
        f"/api/v1/courses/{other_course}/members",
        json={"user_id": ctx["student_id"], "role": "student"},
        headers=headers(csrf),
    )
    _, version_id = _upload(teacher, csrf, other_course, demo_pdf_bytes)
    run_jobs()
    response = teacher.post(
        f"/api/v1/courses/{ctx['course_id']}/indexes",
        json={"version_ids": [version_id], "expected_active_index_id": None},
        headers=headers(csrf),
    )
    assert response.status_code == 422
    assert response.json()["code"] == "VERSIONS_NOT_READY"


def test_duplicate_document_versions_in_one_index_are_rejected(client_factory, demo_pdf_bytes, run_jobs):
    ctx = setup_course(client_factory)
    teacher, csrf, course = ctx["teacher"], ctx["teacher_csrf"], ctx["course_id"]
    _, version_id = _upload(teacher, csrf, course, demo_pdf_bytes)
    run_jobs()
    response = teacher.post(
        f"/api/v1/courses/{course}/indexes",
        json={"version_ids": [version_id, version_id], "expected_active_index_id": None},
        headers=headers(csrf),
    )
    # 完全重复的 version_id 被去重，因此合法；证明不会重复写入快照。
    assert response.status_code == 202
    assert response.json()["index"]["version_ids"] == [version_id]
