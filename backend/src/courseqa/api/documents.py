"""资料元数据、版本上传、撤销、解析预览与受保护原文件访问。"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from courseqa.api.deps import (
    CurrentUser,
    DbSession,
    SettingsDep,
    require_course,
    require_csrf,
    require_member,
)
from courseqa.api.schemas import DocumentCreateRequest
from courseqa.api.serializers import document_payload, job_payload, version_payload
from courseqa.domains.audit import service as audit
from courseqa.domains.documents.service import (
    active_version_ids,
    create_document,
    get_document,
    latest_job,
    list_documents,
    revoke_document,
    upload_version,
    version_for_viewer,
)
from courseqa.domains.documents.storage import Storage
from courseqa.errors import FORBIDDEN, NOT_FOUND, AppError, err
from courseqa.infrastructure.orm import (
    Document,
    DocumentStatus,
    DocumentVersion,
    MemberRole,
    Page,
    VersionStatus,
)

router = APIRouter(tags=["documents"])


def get_storage(request: Request) -> Storage:
    return request.app.state.storage


@router.get("/courses/{course_id}/documents")
async def list_course_documents(
    course_id: uuid.UUID, ctx: CurrentUser, db: DbSession
) -> dict:
    membership = await require_member(course_id, ctx, db)
    course = await require_course(course_id, ctx, db)
    rows = await list_documents(db, course=course, role=membership.role)
    items = []
    for document, version in rows:
        job = await latest_job(db, version.id) if version else None
        items.append(
            document_payload(
                document,
                version=version,
                job=job,
                include_authorization=membership.role == MemberRole.teacher,
            )
        )
    return {
        "items": items,
        "active_index_id": str(course.active_index_id) if course.active_index_id else None,
    }


@router.post(
    "/courses/{course_id}/documents",
    status_code=201,
    dependencies=[Depends(require_csrf)],
)
async def create_course_document(
    course_id: uuid.UUID,
    payload: DocumentCreateRequest,
    ctx: CurrentUser,
    db: DbSession,
    request: Request,
) -> dict:
    membership = await require_member(course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    course = await require_course(course_id, ctx, db)
    document = await create_document(
        db,
        course=course,
        created_by=ctx.user_id,
        title=payload.title,
        source=payload.source,
        authorization_basis=payload.authorization_basis,
        external_processing_allowed=payload.external_processing_allowed,
    )
    audit.record(
        db,
        action="document_created",
        user_id=ctx.user_id,
        course_id=course.id,
        object_type="document",
        object_id=document.id,
        request_id=getattr(request.state, "request_id", None),
        detail={"source": document.source},
    )
    await db.commit()
    return {
        "document": document_payload(
            document, version=None, job=None, include_authorization=True
        )
    }


@router.post(
    "/courses/{course_id}/documents/batch",
    status_code=202,
    dependencies=[Depends(require_csrf)],
)
async def batch_upload_documents(
    course_id: uuid.UUID,
    request: Request,
    ctx: CurrentUser,
    db: DbSession,
    settings: SettingsDep,
    files: Annotated[list[UploadFile], File()],
    title_prefix: Annotated[str, Form()] = "",
    source: Annotated[str, Form()] = "",
    authorization_basis: Annotated[str, Form()] = "",
    external_processing_allowed: Annotated[bool, Form()] = False,
) -> dict:
    membership = await require_member(course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    course = await require_course(course_id, ctx, db)
    if not files:
        raise err("NO_FILES", "请选择至少一个 PDF 文件。", 422)
    if len(files) > 20:
        raise err("TOO_MANY_FILES", "单次批量上传最多 20 个文件。", 422)
    if not source.strip() or not authorization_basis.strip():
        raise err("VALIDATION_ERROR", "请填写来源与授权依据。", 422)
    results = []
    for upload in files:
        filename = upload.filename or "document.pdf"
        data = await upload.read(settings.max_upload_bytes + 1)
        title = f"{title_prefix.strip()} {Path(filename).stem}".strip()[:256]
        try:
            document = await create_document(
                db,
                course=course,
                created_by=ctx.user_id,
                title=title or Path(filename).stem[:256],
                source=source,
                authorization_basis=authorization_basis,
                external_processing_allowed=external_processing_allowed,
            )
            version, job, duplicate_of = await upload_version(
                db,
                document=document,
                uploader_id=ctx.user_id,
                filename=filename,
                content_type=upload.content_type,
                data=data,
                settings=settings,
                storage=get_storage(request),
            )
            audit.record(
                db,
                action="version_uploaded",
                user_id=ctx.user_id,
                course_id=course.id,
                object_type="document_version",
                object_id=version.id,
                request_id=getattr(request.state, "request_id", None),
                detail={"duplicate": duplicate_of is version, "version_no": version.version_no},
            )
            await db.commit()
            results.append(
                {
                    "file": filename,
                    "status": "accepted",
                    "document": document_payload(
                        document, version=version, job=job, include_authorization=True
                    ),
                    "version": version_payload(version),
                    "job": job_payload(job),
                    "duplicate": duplicate_of is version,
                }
            )
        except AppError as exc:
            await db.rollback()
            results.append(
                {
                    "file": filename,
                    "status": "rejected",
                    "error": {"code": exc.code, "message": exc.message},
                }
            )
        except Exception:  # noqa: BLE001 - 单文件失败不影响其他文件，返回稳定错误
            await db.rollback()
            results.append(
                {
                    "file": filename,
                    "status": "rejected",
                    "error": {"code": "UPLOAD_FAILED", "message": "该文件上传失败，请重试。"},
                }
            )
    accepted = sum(1 for item in results if item["status"] == "accepted")
    return {"items": results, "accepted": accepted, "failed": len(results) - accepted}


@router.post(
    "/documents/{document_id}/versions",
    status_code=202,
    dependencies=[Depends(require_csrf)],
)
async def upload_document_version(
    document_id: uuid.UUID,
    request: Request,
    ctx: CurrentUser,
    db: DbSession,
    settings: SettingsDep,
    file: Annotated[UploadFile, File()],
) -> dict:
    document = await get_document(db, document_id)
    membership = await require_member(document.course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    if document.status == DocumentStatus.revoked:
        raise err("DOCUMENT_REVOKED", "该资料已撤销，不能上传新版本。", 409)
    data = await file.read(settings.max_upload_bytes + 1)
    version, job, duplicate_of = await upload_version(
        db,
        document=document,
        uploader_id=ctx.user_id,
        filename=file.filename,
        content_type=file.content_type,
        data=data,
        settings=settings,
        storage=get_storage(request),
    )
    duplicate = duplicate_of is version
    audit.record(
        db,
        action="version_uploaded",
        user_id=ctx.user_id,
        course_id=document.course_id,
        object_type="document_version",
        object_id=version.id,
        request_id=getattr(request.state, "request_id", None),
        detail={"duplicate": duplicate, "version_no": version.version_no},
    )
    await db.commit()
    return {
        "version": version_payload(version),
        "job": job_payload(job),
        "duplicate": duplicate,
        "duplicate_of_version_id": (
            str(duplicate_of.id)
            if duplicate_of is not None and duplicate_of.id != version.id
            else None
        ),
    }


@router.get("/documents/{document_id}/versions")
async def list_document_versions(
    document_id: uuid.UUID, ctx: CurrentUser, db: DbSession
) -> dict:
    document = await get_document(db, document_id)
    membership = await require_member(document.course_id, ctx, db)
    course = await require_course(document.course_id, ctx, db)
    versions = list(
        (
            await db.execute(
                select(DocumentVersion)
                .where(DocumentVersion.document_id == document.id)
                .order_by(DocumentVersion.version_no.desc())
            )
        ).scalars()
    )
    if membership.role != MemberRole.teacher:
        allowed = await active_version_ids(db, course)
        versions = [
            version
            for version in versions
            if version.id in allowed and version.status == VersionStatus.ready
        ]
    items = []
    for version in versions:
        job = await latest_job(db, version.id)
        items.append({**version_payload(version), "job": job_payload(job)})
    return {"items": items}


@router.post("/documents/{document_id}/revoke", dependencies=[Depends(require_csrf)])
async def revoke(
    document_id: uuid.UUID, ctx: CurrentUser, db: DbSession, request: Request
) -> dict:
    document = await get_document(db, document_id)
    membership = await require_member(document.course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    if document.status == DocumentStatus.revoked:
        return {"status": "revoked", "affected_versions": 0}
    affected = await revoke_document(db, document)
    audit.record(
        db,
        action="document_revoked",
        user_id=ctx.user_id,
        course_id=document.course_id,
        object_type="document",
        object_id=document.id,
        request_id=getattr(request.state, "request_id", None),
        detail={"count": affected},
    )
    await db.commit()
    return {"status": "revoked", "affected_versions": affected}


@router.get("/versions/{version_id}/preview")
async def preview_version(
    version_id: uuid.UUID,
    ctx: CurrentUser,
    db: DbSession,
    page: int = 1,
) -> dict:
    version = await db.get(DocumentVersion, version_id)
    if version is None:
        raise err(*NOT_FOUND)
    document = await db.get(Document, version.document_id)
    if document is None:
        raise err(*NOT_FOUND)
    if document.status != DocumentStatus.active or version.status != VersionStatus.ready:
        raise err(*NOT_FOUND)
    membership = await require_member(document.course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    if page < 1:
        raise err("INVALID_PAGE", "页码必须从 1 开始。", 422)
    total = (
        await db.execute(select(func.count(Page.id)).where(Page.version_id == version.id))
    ).scalar_one()
    if total and page > total:
        raise err("INVALID_PAGE", "请求的物理页不存在。", 422)
    page_row = (
        await db.execute(
            select(Page).where(Page.version_id == version.id, Page.page_no == page)
        )
    ).scalar_one_or_none()
    empty_count = (
        await db.execute(
            select(func.count(Page.id)).where(
                Page.version_id == version.id, Page.is_empty.is_(True)
            )
        )
    ).scalar_one()
    return {
        "version": version_payload(version),
        "page_count": int(total),
        "empty_page_count": int(empty_count),
        "page": (
            {
                "page_no": page_row.page_no,
                "char_count": page_row.char_count,
                "is_empty": page_row.is_empty,
                "warning": page_row.warning,
                "text": page_row.text[:8000],
                "normalized_text": page_row.normalized_text[:8000],
            }
            if page_row
            else None
        ),
    }


@router.get("/versions/{version_id}/file")
async def version_file(
    version_id: uuid.UUID, ctx: CurrentUser, db: DbSession, request: Request
) -> FileResponse:
    version = await db.get(DocumentVersion, version_id)
    if version is None:
        raise err(*NOT_FOUND)
    document = await db.get(Document, version.document_id)
    if document is None:
        raise err(*NOT_FOUND)
    membership = await require_member(document.course_id, ctx, db)
    course = await require_course(document.course_id, ctx, db)
    version, document = await version_for_viewer(
        db, version_id=version_id, course=course, role=membership.role
    )
    storage = get_storage(request)
    if not storage.exists(version.storage_key):
        raise err("FILE_MISSING", "原文件暂不可用，请联系管理员检查存储恢复。", 503)
    response = FileResponse(
        storage.path_for(version.storage_key),
        media_type="application/pdf",
        filename=f"document-v{version.version_no}.pdf",
        content_disposition_type="inline",
    )
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response
