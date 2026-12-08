from fastapi.testclient import TestClient

from courseqa.api.health import get_database_check
from courseqa.main import create_app


def test_liveness_does_not_require_database():
    response = TestClient(create_app()).get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_readiness_returns_503_when_database_check_fails():
    async def unavailable():
        return False

    app = create_app()
    app.dependency_overrides[get_database_check] = lambda: unavailable
    response = TestClient(app).get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}
