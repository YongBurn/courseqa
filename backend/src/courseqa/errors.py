"""统一业务错误：稳定错误码、面向用户的消息与 HTTP 状态。

错误响应体统一为 {"code", "message", "request_id"}；message 面向用户，
不得包含堆栈、内部路径或密钥。常见业务码与《接口设计与联调说明》保持一致。
"""

from __future__ import annotations

from fastapi import Request, status
from fastapi.responses import JSONResponse

HTTP_200 = status.HTTP_200_OK


class AppError(Exception):
    status_code: int = status.HTTP_400_BAD_REQUEST

    def __init__(self, code: str, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        if status_code is not None:
            self.status_code = status_code


def err(code: str, message: str, status_code: int | None = None) -> AppError:
    return AppError(code, message, status_code)


# —— 通用 ——
NOT_AUTHENTICATED = ("NOT_AUTHENTICATED", "未登录或会话已过期，请重新登录。", 401)
CSRF_INVALID = ("CSRF_INVALID", "缺少或无效的 CSRF 令牌，请刷新页面后重试。", 403)
FORBIDDEN = ("FORBIDDEN", "当前账号在该课程内没有执行此操作的权限。", 403)
NOT_FOUND = ("NOT_FOUND", "请求的对象不存在或无权访问。", 404)
VALIDATION_ERROR = ("VALIDATION_ERROR", "请求内容不合法，请检查后重试。", 422)
RATE_LIMITED = ("RATE_LIMITED", "操作过于频繁，请稍后再试。", 429)
IDEMPOTENCY_CONFLICT = ("IDEMPOTENCY_CONFLICT", "相同幂等键的请求正在处理中，请稍后查看结果。", 409)
INVALID_IDEMPOTENCY = ("INVALID_IDEMPOTENCY", "缺少或非法的 Idempotency-Key 请求头。", 422)
LOGIN_LOCKED = ("LOGIN_LOCKED", "登录失败次数过多，请稍后再试。", 429)
ORIGIN_INVALID = ("ORIGIN_INVALID", "请求来源不被允许。", 403)
INVALID_CREDENTIALS = ("INVALID_CREDENTIALS", "用户名或密码错误。", 401)


# —— 业务（命名与设计文档一致）——
NO_PUBLISHED_INDEX = ("NO_PUBLISHED_INDEX", "课程还没有已发布的资料索引，请等待教师发布后提问。", 409)
UNSUPPORTED_PDF = ("UNSUPPORTED_PDF", "不支持的文件类型或文件已加密损坏。", 415)
INVALID_PDF = ("INVALID_PDF", "文件不是可解析的 PDF。", 415)
NO_EXTRACTABLE_TEXT = ("NO_EXTRACTABLE_TEXT", "PDF 中没有可提取的文字（可能是扫描件），无法导入。", 422)
UPLOAD_TOO_LARGE = ("UPLOAD_TOO_LARGE", "文件超过 30 MiB 大小限制，请压缩或按章节拆分后上传。", 413)
TOO_MANY_PAGES = ("TOO_MANY_PAGES", "PDF 页数超过 300 页限制，请按章节拆分后上传。", 422)
INDEX_CONFLICT = ("INDEX_CONFLICT", "课程活跃索引已被其他操作更新，请刷新后基于最新状态重试。", 409)
INDEX_NOT_READY = ("INDEX_NOT_READY", "索引尚未构建完成，不能发布。", 409)
VERSIONS_NOT_READY = ("VERSIONS_NOT_READY", "所选资料版本尚未完成解析或已被撤销。", 422)
MEMBERSHIP_REVOKED = ("MEMBERSHIP_REVOKED", "你已不属于该课程，相关内容不可访问。", 403)
EXTERNAL_PROCESSING_DENIED = (
    "EXTERNAL_PROCESSING_DENIED",
    "所选证据包含不允许发送到外部模型端点的资料，请更换获准的本地端点。",
    409,
)
MODEL_TIMEOUT = ("MODEL_TIMEOUT", "生成服务响应超时，请稍后在历史中查看状态后重试。", 504)
MODEL_FAILED = ("MODEL_FAILED", "生成服务暂时不可用，请稍后重试。", 502)
INVALID_CITATION = ("INVALID_CITATION", "回答引用校验未通过，本次回答不可用，请重试。", 502)
QUESTION_TOO_LONG = ("QUESTION_TOO_LONG", "问题长度需在 1 到 1000 个字符之间。", 422)
JOB_NOT_RETRYABLE = ("JOB_NOT_RETRYABLE", "该任务失败原因不可通过重试解决。", 409)
INVALID_MEMBER_ROLE = ("INVALID_MEMBER_ROLE", "课程角色只能是教师或学生。", 422)
LAST_TEACHER = ("LAST_TEACHER", "课程至少需要保留一名负责教师。", 409)
FEEDBACK_NOT_ALLOWED = ("FEEDBACK_NOT_ALLOWED", "只能对本人收到的回答提交反馈。", 403)
EVIDENCE_REVOKED = ("EVIDENCE_REVOKED", "回答所依据的资料已被撤销或你已失去访问权限。", 410)


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message, "request_id": request_id},
    )
