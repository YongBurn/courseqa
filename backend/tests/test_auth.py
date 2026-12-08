"""FR01：登录、登出、当前用户、会话撤销与 CSRF。"""

from __future__ import annotations

from tests.conftest import headers, login


def test_login_me_and_csrf_rotation(client):
    csrf = login(client, "admin", "Admin-pass-2026")
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body["user"]["role"] == "admin"
    assert body["csrf_token"] != csrf
    # 旧 CSRF 在 /me 轮换后失效，写操作被拒绝。
    response = client.post(
        "/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_INVALID"


def test_login_origin_guard_allows_direct_api_frontend(client):
    allowed = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "Admin-pass-2026"},
        headers={"Origin": "http://127.0.0.1:8000"},
    )
    assert allowed.status_code == 200
    client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": allowed.json()["csrf_token"]})
    denied = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "Admin-pass-2026"},
        headers={"Origin": "http://evil.example"},
    )
    assert denied.status_code == 403
    assert denied.json()["code"] == "ORIGIN_INVALID"


def test_wrong_password_is_generic(client):
    response = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "wrong-password"}
    )
    assert response.status_code == 401
    assert response.json()["code"] == "INVALID_CREDENTIALS"
    assert "admin" not in response.json()["message"]
    assert "密码错误" in response.json()["message"]


def test_login_lockout_after_repeated_failures(client):
    for _ in range(5):
        response = client.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "bad-password"}
        )
        assert response.status_code == 401
    response = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "Admin-pass-2026"}
    )
    assert response.status_code == 429
    assert response.json()["code"] == "LOGIN_LOCKED"


def test_logout_revokes_session(client):
    csrf = login(client, "admin", "Admin-pass-2026")
    response = client.post("/api/v1/auth/logout", headers=headers(csrf))
    assert response.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_write_requires_csrf(client):
    login(client, "admin", "Admin-pass-2026")
    response = client.post("/api/v1/admin/users", json={
        "username": "no_csrf", "password": "User-pass-2026", "display_name": "x", "role": "student"
    })
    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_INVALID"


def test_disabled_user_sessions_are_revoked(client, second_client):
    admin_csrf = login(client, "admin", "Admin-pass-2026")
    response = client.post(
        "/api/v1/admin/users",
        json={"username": "disabled_user", "password": "User-pass-2026", "display_name": "禁用用户", "role": "student"},
        headers=headers(admin_csrf),
    )
    assert response.status_code == 201
    user_id = response.json()["user"]["id"]

    login(second_client, "disabled_user", "User-pass-2026")
    assert second_client.get("/api/v1/auth/me").status_code == 200

    disable = client.patch(
        f"/api/v1/admin/users/{user_id}",
        json={"is_active": False},
        headers=headers(admin_csrf),
    )
    assert disable.status_code == 200
    assert second_client.get("/api/v1/auth/me").status_code == 401
    assert client.post(
        "/api/v1/auth/login",
        json={"username": "disabled_user", "password": "User-pass-2026"},
    ).status_code == 401


def test_password_reset_revokes_sessions(client, second_client):
    admin_csrf = login(client, "admin", "Admin-pass-2026")
    response = client.post(
        "/api/v1/admin/users",
        json={"username": "reset_user", "password": "User-pass-2026", "display_name": "重置", "role": "student"},
        headers=headers(admin_csrf),
    )
    user_id = response.json()["user"]["id"]
    login(second_client, "reset_user", "User-pass-2026")
    assert second_client.get("/api/v1/auth/me").status_code == 200
    reset = client.post(
        f"/api/v1/admin/users/{user_id}/password",
        json={"password": "New-pass-2026"},
        headers=headers(admin_csrf),
    )
    assert reset.status_code == 200
    assert second_client.get("/api/v1/auth/me").status_code == 401
    assert client.post(
        "/api/v1/auth/login", json={"username": "reset_user", "password": "User-pass-2026"}
    ).status_code == 401
