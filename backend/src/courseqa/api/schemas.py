"""HTTP 请求模型。响应以显式字典序列化，字段与设计文档保持一致。"""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=10, max_length=256)
    display_name: str = Field(min_length=1, max_length=64)
    role: Literal["admin", "teacher", "student"] = "student"


class UpdateUserRequest(BaseModel):
    is_active: bool


class ResetPasswordRequest(BaseModel):
    password: str = Field(min_length=10, max_length=256)


class CreateCourseRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    teacher_id: uuid.UUID


class MemberRequest(BaseModel):
    user_id: uuid.UUID | None = None
    username: str | None = Field(default=None, max_length=64)
    role: Literal["teacher", "student"]


class DocumentCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    source: str = Field(min_length=1, max_length=256)
    authorization_basis: str = Field(min_length=1, max_length=256)
    external_processing_allowed: bool = False


class IndexCreateRequest(BaseModel):
    version_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    expected_active_index_id: uuid.UUID | None = None


class PublishRequest(BaseModel):
    expected_active_index_id: uuid.UUID | None = None


class SessionCreateRequest(BaseModel):
    title: str = Field(default="新的问答", max_length=128)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class SearchRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class FeedbackRequest(BaseModel):
    rating: Literal["helpful", "problem"]
    reason_category: Literal[
        "incorrect_answer",
        "missing_evidence",
        "citation_unsupported",
        "hard_to_understand",
        "other",
    ] = "other"
    comment: str = Field(default="", max_length=2000)


class FeedbackPatchRequest(BaseModel):
    status: Literal["open", "processing", "resolved"]
    handled_note: str = Field(default="", max_length=512)


class RetryRequest(BaseModel):
    pass
