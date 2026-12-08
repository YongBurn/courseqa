# CourseQA Architecture Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create a bootable architecture foundation for the course QA system, with separable FastAPI, PostgreSQL/pgvector, worker, and Vue 3/TypeScript entry points plus health checks and reproducible local setup.

**Architecture:** The backend will be a `src/`-layout Python package. FastAPI owns HTTP composition and readiness checks; database access is isolated behind infrastructure helpers; the worker is a separate process entry point; frontend and backend communicate through same-origin `/api/v1` contracts. Domain modules are kept in distinct packages so later FR01–FR20 work can add behavior without moving the boundaries.

**Tech Stack:** Python 3.12, FastAPI, Pydantic Settings, SQLAlchemy 2 async, Alembic, PostgreSQL with pgvector, pytest/httpx; Vue 3, TypeScript, Vite, Vue Router; Docker Compose configuration for local services.

**Spec:** `docs/superpowers/specs/2026-10-27-courseqa-engineering-spec.md`

## Global Constraints

- Use a single-course research scope; do not implement cross-course retrieval or inference.
- Accept authorized text PDFs only; maximum file size 30 MiB and maximum 300 physical pages.
- Keep PostgreSQL and original files private; never put credentials or real course PDFs in source control.
- Keep model adapters separate from application authorization; model services never decide access rights.
- The embedding contract is 512 dimensions and must validate the configured model output.
- Retrieval defaults are BM25 20 candidates, vector 20 candidates, RRF constant 60, and no more than 8 evidence chunks in the generation context.
- Keep evidence insufficiency (`refused`) distinct from service or validation errors (`failed`).
- Do not describe generated fixtures, fake providers, or unrun measurements as real course data or experimental results.
- Current workspace has bundled Python 3.12.14 and Node 24.19.0; Docker and a Git repository are not currently available. Backend dependencies are not installed. Do not claim database/container integration tests passed unless those tools become available.

---

## Initial File Map

```text
.env.example                         Safe local configuration names and non-secret examples
.gitignore                           Ignore local secrets, virtual environments, build output and private data
README.md                            Setup, architecture, run and verification instructions
backend/pyproject.toml               Backend package metadata and pinned-compatible dependencies
backend/src/courseqa/config.py       Typed environment configuration
backend/src/courseqa/main.py         FastAPI app factory and executable entrypoint
backend/src/courseqa/api/health.py   Liveness and dependency-injected readiness routes
backend/src/courseqa/infrastructure/database.py  Async engine/session and DB ping
backend/src/courseqa/worker/main.py  Separate worker process entrypoint and graceful lifecycle
backend/src/courseqa/domains/*/      Stable package boundaries for the specified domains
backend/tests/                       Config, API and infrastructure contract tests
frontend/package.json                Frontend scripts and dependencies
frontend/src/main.ts                 Vue application startup
frontend/src/App.vue                 Minimal application shell
frontend/src/router/index.ts         Frontend route composition
frontend/src/pages/SystemStatusPage.vue  Honest backend status/empty state
infra/compose.yaml                   PostgreSQL/pgvector, API and worker service wiring
backend/Dockerfile                   Reproducible backend container build
frontend/Dockerfile                  Frontend production build/container wiring
```

## Task 1: Backend Package and Configuration

**Files:**
- Create: `backend/pyproject.toml`
- Create: `backend/src/courseqa/__init__.py`
- Create: `backend/src/courseqa/config.py`
- Create: `backend/tests/test_config.py`
- Create: `.env.example`
- Create: `.gitignore`

**Interfaces:**
- Produces `Settings` and `get_settings()`. `Settings` includes `environment`, `database_url`, `storage_root`, `api_prefix`, and optional model endpoint names; it contains no secret values in defaults.
- Environment variables use the `COURSEQA_` prefix. Production configuration rejects an absent database URL and placeholder secrets when secret-bearing settings are added.

- [ ] **Step 1: Write config tests first**

```python
from courseqa.config import Settings


def test_settings_read_database_url_from_prefixed_environment(monkeypatch):
    monkeypatch.setenv("COURSEQA_DATABASE_URL", "postgresql+asyncpg://qa:qa@localhost:5432/qa")
    settings = Settings()
    assert settings.database_url == "postgresql+asyncpg://qa:qa@localhost:5432/qa"


def test_settings_default_storage_is_private_relative_path():
    settings = Settings(database_url="postgresql+asyncpg://qa:qa@localhost:5432/qa")
    assert settings.storage_root.as_posix() == "var/private"
```

- [ ] **Step 2: Run `python -m pytest tests/test_config.py -q` from `backend/`; confirm it fails because `courseqa.config` does not exist.**
- [ ] **Step 3: Add package metadata for Python 3.12+, runtime dependencies (FastAPI, Pydantic Settings, SQLAlchemy async, asyncpg, Alembic, pgvector) and test dependencies (pytest, pytest-asyncio, httpx). Configure pytest to discover `tests/` and install `src/` package layout.**
- [ ] **Step 4: Implement immutable typed settings with `COURSEQA_` prefix, development-safe non-secret defaults, required database URL, and `Path("var/private")` storage default. Do not add real tokens, credentials, or model keys.**
- [ ] **Step 5: Run `python -m pytest tests/test_config.py -q`; expected result: both tests pass.**

## Task 2: Database Boundary and Health API

**Files:**
- Create: `backend/src/courseqa/infrastructure/__init__.py`
- Create: `backend/src/courseqa/infrastructure/database.py`
- Create: `backend/src/courseqa/api/__init__.py`
- Create: `backend/src/courseqa/api/health.py`
- Create: `backend/src/courseqa/main.py`
- Create: `backend/tests/test_health.py`

**Interfaces:**
- `create_app(settings: Settings | None = None) -> FastAPI`
- `GET /health/live` returns `{"status":"alive"}` without a database dependency.
- `GET /health/ready` invokes an injectable async database checker and returns `{"status":"ready"}` only when the DB check succeeds; otherwise it returns HTTP 503 with a safe `{"status":"not_ready"}` body.
- `create_engine_and_session(settings)` creates the async SQLAlchemy engine/session factory; `check_database(session_factory)` runs `SELECT 1` and does not expose connection details in its public error.

- [ ] **Step 1: Write API tests first**

```python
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
```

- [ ] **Step 2: Run `python -m pytest tests/test_health.py -q`; confirm it fails because the app and health router do not exist.**
- [ ] **Step 3: Implement the async database engine/session boundary and dependency-injected health router. Ensure application shutdown disposes the engine.**
- [ ] **Step 4: Run `python -m pytest tests/test_config.py tests/test_health.py -q`; expected result: all tests pass, including the DB-down path without requiring a real database.**
- [ ] **Step 5: Run `python -m courseqa.main` only if a local database is configured; otherwise verify app import and OpenAPI generation with `python -c "from courseqa.main import create_app; print(create_app().openapi()['info']['title'])"`.**

## Task 3: Domain Boundaries and Worker Entrypoint

**Files:**
- Create: `backend/src/courseqa/domains/auth/__init__.py`
- Create: `backend/src/courseqa/domains/courses/__init__.py`
- Create: `backend/src/courseqa/domains/documents/__init__.py`
- Create: `backend/src/courseqa/domains/ingestion/__init__.py`
- Create: `backend/src/courseqa/domains/indexing/__init__.py`
- Create: `backend/src/courseqa/domains/retrieval/__init__.py`
- Create: `backend/src/courseqa/domains/qa/__init__.py`
- Create: `backend/src/courseqa/domains/feedback/__init__.py`
- Create: `backend/src/courseqa/domains/audit/__init__.py`
- Create: `backend/src/courseqa/domains/evaluation/__init__.py`
- Create: `backend/src/courseqa/worker/__init__.py`
- Create: `backend/src/courseqa/worker/main.py`
- Create: `backend/tests/test_architecture.py`

**Interfaces:**
- Domain packages own their domain rules and do not import HTTP route modules.
- `python -m courseqa.worker.main` is a distinct process entrypoint, validates startup configuration, reports a clear dependency failure, handles SIGINT/SIGTERM, and exits cleanly. It must not claim to consume jobs until the durable job implementation is added.

- [ ] **Step 1: Write an architecture import-boundary test asserting each named package imports and domain modules do not import `courseqa.api`.**
- [ ] **Step 2: Run `python -m pytest tests/test_architecture.py -q`; confirm failure for missing packages.**
- [ ] **Step 3: Add concise package docstrings that define each ownership boundary and implement the separate worker entrypoint with graceful signal handling and explicit “worker handlers are not configured” startup status.**
- [ ] **Step 4: Run `python -m pytest tests/test_architecture.py -q`; expected result: all boundaries import and the worker module has a testable `main()` function.**

## Task 4: Vue/TypeScript Frontend Foundation

**Files:**
- Create: `frontend/package.json`
- Create: `frontend/index.html`
- Create: `frontend/tsconfig.json`
- Create: `frontend/vite.config.ts`
- Create: `frontend/src/main.ts`
- Create: `frontend/src/App.vue`
- Create: `frontend/src/router/index.ts`
- Create: `frontend/src/pages/SystemStatusPage.vue`
- Create: `frontend/src/styles.css`

**Interfaces:**
- Router uses the base path `/`; API requests target `/api/v1` and do not store session tokens in browser storage.
- Status page reports backend readiness from `/health/ready`; network errors display a recoverable unavailable state, never a fabricated “ready” status.

- [ ] **Step 1: Add a package script `test:typecheck` that runs `vue-tsc --noEmit` and `build` that runs `vite build`; add Vue 3, Vue Router, TypeScript, Vite, and vue-tsc dependencies.**
- [ ] **Step 2: Add minimal app files with an accessible title, loading/error/ready status text, responsive layout, and no fake course or model data.**
- [ ] **Step 3: Run `npm install` and `npm run test:typecheck` from `frontend/`; expected result: typecheck passes.**
- [ ] **Step 4: Run `npm run build`; expected result: Vite emits a production bundle to `frontend/dist/`.**

## Task 5: Local Service Wiring and Documentation

**Files:**
- Create: `backend/Dockerfile`
- Create: `frontend/Dockerfile`
- Create: `infra/compose.yaml`
- Create: `README.md`

- [ ] **Step 1: Document exact local commands, ports, required environment variables, private file storage location, liveness/readiness difference, and current implementation limits in `README.md`.**
- [ ] **Step 2: Add a backend container using a non-root runtime user and a frontend static build container.**
- [ ] **Step 3: Add Compose services for PostgreSQL/pgvector, API, and a distinct worker command; bind the database and private file volume to non-public service networking. Use health dependencies rather than assuming startup order.**
- [ ] **Step 4: Run `python -m pytest -q` from `backend/`, `npm run test:typecheck` and `npm run build` from `frontend/`.**
- [ ] **Step 5: If Docker is installed, run `docker compose -f infra/compose.yaml config`; otherwise record that Compose runtime validation was unavailable and do not claim the services were launched.**

## Plan Self-Review

- **Spec coverage for this phase:** establishes backend/frontend/process boundaries, config, DB readiness, runtime wiring and setup documentation. It does not claim to implement FR01–FR20. Those behaviors require follow-up feature plans and remain visibly unimplemented after this foundation phase.
- **Placeholder scan:** the worker entrypoint explicitly reports that job handlers are not configured; it does not simulate successful work. The frontend has no seeded “real” course or answer data.
- **Type consistency:** app factory, readiness dependency, settings class and worker `main()` signatures are defined above and reused consistently.
- **Known verification limit:** this host currently has no Docker executable and no installed FastAPI/pytest/SQLAlchemy dependencies. If dependency installation is blocked by network sandboxing, request approval through the supported escalation flow rather than claiming tests passed.
