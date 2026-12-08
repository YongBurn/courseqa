"""Typed application settings loaded from the COURSEQA_ environment namespace."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="COURSEQA_",
        env_file=Path(__file__).resolve().parents[3] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+asyncpg://courseqa:change-me-local@localhost:5432/courseqa"
    storage_root: Path = Path("var/private")
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"

    # —— 会话与安全 ——
    session_ttl_seconds: int = 28800  # 绝对会话期限，默认 8 小时
    session_idle_seconds: int = 1800  # 闲置超时，默认 30 分钟
    cookie_secure: bool = False  # 生产必须为 True（届时使用 __Host- 前缀 Cookie）
    allowed_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:8000,http://127.0.0.1:8000,"
        "http://localhost:8080,http://127.0.0.1:8080"
    )

    # —— 文件与问题限额 ——
    max_upload_bytes: int = 31457280  # 30 MiB
    max_pdf_pages: int = 300
    question_max_chars: int = 1000
    file_retention_days: int = 365
    history_retention_days: int = 30

    # —— 检索参数（起始实验参数，可在开发集调参后冻结）——
    bm25_top_k: int = 20
    vector_top_k: int = 20
    rrf_constant: int = 60
    final_top_k: int = 8
    chunk_target_tokens: int = 320
    chunk_overlap_tokens: int = 48

    # —— 嵌入与生成模型 ——
    embedding_backend: Literal["hash", "sentence_transformers", "fastembed"] = "hash"
    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    embedding_revision: str = "dev-hash-v2"
    embedding_dim: int = 512
    embedding_model_path: str = "var/bge_model"
    generation_backend: Literal["fake", "openai"] = "fake"
    generation_endpoint: str = ""
    generation_api_key: str = ""
    generation_model: str = ""
    model_endpoint_mode: Literal["local", "campus", "external"] = "local"
    request_timeout_seconds: int = 60

    # —— 分块与任务 ——
    chunk_mode: Literal["fixed", "structural"] = "structural"
    worker_poll_seconds: float = 2.0
    job_lease_seconds: int = 120
    job_max_attempts: int = 3
    qa_rate_per_minute: int = 20
    login_max_failures: int = 5
    login_lock_seconds: int = 300

    # —— 可选 OCR（P0 之外；默认关闭）——
    ocr_backend: Literal["none", "rapidocr"] = "none"
    ocr_min_confidence: float = 0.5
    ocr_render_scale: float = 2.0

    # —— 证据感知检索/回答策略（默认关闭，实验开关）——
    query_rewrite_enabled: bool = False
    query_rewrite_max_queries: int = 3
    sufficiency_enabled: bool = False
    sufficiency_min_coverage: float = 0.5
    claim_support_enabled: bool = False
    claim_support_min_similarity: float = 0.55
    conversation_context_max_points: int = 5
    conversation_context_max_chars: int = 900
    extractive_first_enabled: bool = False
    extractive_max_spans: int = 4
    conflict_detection_enabled: bool = False

    @property
    def project_root(self) -> Path:
        return PROJECT_ROOT

    @property
    def storage_path(self) -> Path:
        root = self.storage_root
        return root if root.is_absolute() else (PROJECT_ROOT / root)

    @property
    def allowed_origin_list(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def cookie_name(self) -> str:
        # __Host- 前缀要求 Secure 且不带 Domain；非 HTTPS 开发环境退回普通名。
        return "__Host-courseqa_session" if self.cookie_secure else "courseqa_session"

    @model_validator(mode="after")
    def reject_development_database_in_production(self) -> "Settings":
        if self.environment == "production" and "change-me-local" in self.database_url:
            raise ValueError("Production requires an explicitly configured database URL")
        if self.environment == "production" and not self.cookie_secure:
            raise ValueError("Production requires COURSEQA_COOKIE_SECURE=true")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
