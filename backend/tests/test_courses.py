"""FR02：课程列表、成员授权、对象级权限与管理员边界。"""

from __future__ import annotations

from tests.conftest import create_course, create_user, headers, login


def _setup(client_factory):
    admin = client_factory()
    admin_csrf = login(admin, "admin", "Admin-pass-2026")
    teacher = create_user(admin, admin_csrf, "teacher1")
    teacher2 = create_user(admin, admin_csrf, "teacher2")
    student = create_user(admin, admin_csrf, "student1", role="student")
    student2 = create_user(admin, admin_csrf, "student2", role="student")
    course = create_course(admin, admin_csrf, teacher)
    return admin, admin_csrf, teacher, teacher2, student, student2, course


def test_student_sees_only_member_courses(client_factory):
    _admin, _admin_csrf, _teacher, _, student, _student2, course = _setup(client_factory)
    teacher_client = client_factory()
    teacher_csrf = login(teacher_client, "teacher1", "User-pass-2026")
    added = teacher_client.post(
        f"/api/v1/courses/{course}/members",
        json={"user_id": student, "role": "student"},
        headers=headers(teacher_csrf),
    )
    assert added.status_code == 201

    student_client = client_factory()
    login(student_client, "student1", "User-pass-2026")
    courses = student_client.get("/api/v1/courses").json()["items"]
    assert [item["id"] for item in courses] == [course]
    assert courses[0]["role"] == "student"

    outsider = client_factory()
    login(outsider, "student2", "User-pass-2026")
    assert outsider.get("/api/v1/courses").json()["items"] == []
    assert outsider.get(f"/api/v1/courses/{course}").status_code == 404
    assert outsider.get(f"/api/v1/courses/{course}/documents").status_code == 404


def test_admin_has_no_implicit_course_access(client_factory):
    admin, _admin_csrf, _teacher, _, _, _, course = _setup(client_factory)
    assert admin.get("/api/v1/courses").json()["items"] == []
    assert admin.get(f"/api/v1/courses/{course}").status_code == 404
    assert admin.get(f"/api/v1/courses/{course}/audit").status_code == 404


def test_student_cannot_manage_members_or_documents(client_factory):
    _, _, _teacher, _, student, _, course = _setup(client_factory)
    teacher_client = client_factory()
    teacher_csrf = login(teacher_client, "teacher1", "User-pass-2026")
    teacher_client.post(
        f"/api/v1/courses/{course}/members",
        json={"user_id": student, "role": "student"},
        headers=headers(teacher_csrf),
    )
    student_client = client_factory()
    student_csrf = login(student_client, "student1", "User-pass-2026")
    assert student_client.post(
        f"/api/v1/courses/{course}/members",
        json={"username": "teacher2", "role": "teacher"},
        headers=headers(student_csrf),
    ).status_code == 403
    assert student_client.post(
        f"/api/v1/courses/{course}/documents",
        json={"title": "x", "source": "y", "authorization_basis": "z"},
        headers=headers(student_csrf),
    ).status_code == 403
    assert student_client.post(
        f"/api/v1/courses/{course}/indexes",
        json={"version_ids": ["00000000-0000-4000-8000-000000000000"], "expected_active_index_id": None},
        headers=headers(student_csrf),
    ).status_code == 403


def test_teacher_cannot_assign_teacher_role(client_factory):
    _, _, _teacher, _, _, _, course = _setup(client_factory)
    teacher_client = client_factory()
    teacher_csrf = login(teacher_client, "teacher1", "User-pass-2026")
    response = teacher_client.post(
        f"/api/v1/courses/{course}/members",
        json={"username": "teacher2", "role": "teacher"},
        headers=headers(teacher_csrf),
    )
    assert response.status_code == 403


def test_last_teacher_cannot_be_removed(client_factory):
    _, _, teacher, teacher2, _, _, course = _setup(client_factory)
    teacher_client = client_factory()
    teacher_csrf = login(teacher_client, "teacher1", "User-pass-2026")
    response = teacher_client.delete(
        f"/api/v1/courses/{course}/members/{teacher}", headers=headers(teacher_csrf)
    )
    assert response.status_code == 409
    assert response.json()["code"] == "LAST_TEACHER"

    admin_client = client_factory()
    admin_csrf = login(admin_client, "admin", "Admin-pass-2026")
    # 管理员可分配课程角色，但不会因此获得课程内容访问权。
    added = admin_client.post(
        f"/api/v1/courses/{course}/members",
        json={"user_id": teacher2, "role": "teacher"},
        headers=headers(admin_csrf),
    )
    assert added.status_code == 201
    assert admin_client.get(f"/api/v1/courses/{course}").status_code == 404
    teacher2_client = client_factory()
    teacher2_csrf = login(teacher2_client, "teacher2", "User-pass-2026")
    removed = teacher2_client.delete(
        f"/api/v1/courses/{course}/members/{teacher}", headers=headers(teacher2_csrf)
    )
    assert removed.status_code == 200
    assert teacher_client.get(f"/api/v1/courses/{course}").status_code == 404
