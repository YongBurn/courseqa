"""问答会话、提问、历史与引用查看。"""

from __future__ import annotations

import io
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy import select

from courseqa.api.deps import (
    CurrentUser,
    DbSession,
    SettingsDep,
    encode_cursor,
    pagination_params,
    require_course,
    require_csrf,
    require_member,
)
from courseqa.api.schemas import AskRequest, SearchRequest, SessionCreateRequest
from courseqa.domains.audit import service as audit
from courseqa.domains.qa.service import (
    active_index,
    citation_payload_for_viewer,
    create_session,
    delete_session,
    get_owned_session,
    list_messages,
    list_sessions,
    message_payload,
    submit_question,
)
from courseqa.domains.retrieval.service import retrieve
from courseqa.errors import (
    FORBIDDEN,
    INVALID_IDEMPOTENCY,
    NO_PUBLISHED_INDEX,
    NOT_FOUND,
    err,
)
from courseqa.infrastructure.orm import Citation, DocumentVersion, MemberRole, Page, QaMessage

router = APIRouter(tags=["qa"])


@router.post(
    "/courses/{course_id}/sessions", status_code=201, dependencies=[Depends(require_csrf)]
)
async def create_qa_session(
    course_id: uuid.UUID,
    payload: SessionCreateRequest,
    ctx: CurrentUser,
    db: DbSession,
) -> dict:
    await require_member(course_id, ctx, db)
    course = await require_course(course_id, ctx, db)
    row = await create_session(db, course=course, user_id=ctx.user_id)
    row.title = payload.title.strip()[:128] or "新的问答"
    await db.commit()
    return {
        "session": {
            "session_id": str(row.id),
            "course_id": str(row.course_id),
            "title": row.title,
            "created_at": row.created_at.isoformat(),
        }
    }


@router.get("/courses/{course_id}/sessions")
async def list_qa_sessions(
    course_id: uuid.UUID,
    ctx: CurrentUser,
    db: DbSession,
    params: Annotated[tuple[int, tuple | None], Depends(pagination_params)],
) -> dict:
    await require_member(course_id, ctx, db)
    limit, cursor = params
    rows = await list_sessions(
        db, course_id=course_id, user_id=ctx.user_id, limit=limit, cursor=cursor
    )
    items = [
        {
            "session_id": str(row.id),
            "title": row.title,
            "created_at": row.created_at.isoformat(),
            "last_message_at": row.last_message_at.isoformat() if row.last_message_at else None,
        }
        for row in rows
    ]
    next_cursor = (
        encode_cursor(rows[-1].created_at, rows[-1].id) if len(rows) == limit and rows else None
    )
    return {"items": items, "next_cursor": next_cursor}


@router.get("/sessions/{session_id}")
async def session_detail(session_id: uuid.UUID, ctx: CurrentUser, db: DbSession) -> dict:
    session = await get_owned_session(db, session_id=session_id, user_id=ctx.user_id)
    return {
        "session": {
            "session_id": str(session.id),
            "course_id": str(session.course_id),
            "title": session.title,
            "created_at": session.created_at.isoformat(),
        }
    }


@router.delete("/sessions/{session_id}", dependencies=[Depends(require_csrf)])
async def remove_session(
    session_id: uuid.UUID, ctx: CurrentUser, db: DbSession, request: Request
) -> dict:
    session = await get_owned_session(db, session_id=session_id, user_id=ctx.user_id)
    await delete_session(db, session)
    audit.record(
        db,
        action="qa_session_deleted",
        user_id=ctx.user_id,
        course_id=session.course_id,
        object_type="qa_session",
        object_id=session.id,
        request_id=getattr(request.state, "request_id", None),
    )
    await db.commit()
    return {"status": "deleted"}


@router.post("/sessions/{session_id}/messages", dependencies=[Depends(require_csrf)])
async def ask_question(
    session_id: uuid.UUID,
    payload: AskRequest,
    ctx: CurrentUser,
    db: DbSession,
    settings: SettingsDep,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict:
    if not idempotency_key:
        raise err(*INVALID_IDEMPOTENCY)
    try:
        key = uuid.UUID(idempotency_key)
    except ValueError:
        raise err(*INVALID_IDEMPOTENCY)
    session = await get_owned_session(db, session_id=session_id, user_id=ctx.user_id)
    course = await require_course(session.course_id, ctx, db)
    answer = await submit_question(
        db,
        user=ctx.user,
        course=course,
        session=session,
        question=payload.question,
        idempotency_key=key,
        settings=settings,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"answer": answer}


@router.get("/sessions/{session_id}/messages")
async def session_messages(session_id: uuid.UUID, ctx: CurrentUser, db: DbSession) -> dict:
    session = await get_owned_session(db, session_id=session_id, user_id=ctx.user_id)
    messages = await list_messages(db, session)
    return {"items": messages}


@router.get("/citations/{citation_id}")
async def get_citation(citation_id: uuid.UUID, ctx: CurrentUser, db: DbSession) -> dict:
    row = (
        await db.execute(
            select(QaMessage.course_id)
            .join(Citation, Citation.message_id == QaMessage.id)
            .where(Citation.id == citation_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise err(*NOT_FOUND)
    membership = await require_member(row, ctx, db)
    payload = await citation_payload_for_viewer(
        db, citation_id=citation_id, viewer=ctx.user, membership_role=membership.role
    )
    page_row = (
        await db.execute(
            select(Page).where(
                Page.version_id == uuid.UUID(str(payload["version_id"])),
                Page.page_no == payload["page_no"],
            )
        )
    ).scalar_one_or_none()
    if page_row is not None:
        payload["page_text"] = page_row.text[:8000]
        payload["page_warning"] = page_row.warning
    payload["page_image_url"] = f"/api/v1/citations/{citation_id}/page-image"
    return {"citation": payload}


@router.get("/citations/{citation_id}/page-image")
async def get_citation_page_image(
    citation_id: uuid.UUID, ctx: CurrentUser, db: DbSession, request: Request
) -> Response:
    row = (
        await db.execute(
            select(QaMessage.course_id)
            .join(Citation, Citation.message_id == QaMessage.id)
            .where(Citation.id == citation_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise err(*NOT_FOUND)
    membership = await require_member(row, ctx, db)
    payload = await citation_payload_for_viewer(
        db, citation_id=citation_id, viewer=ctx.user, membership_role=membership.role
    )
    version = await db.get(DocumentVersion, uuid.UUID(str(payload["version_id"])))
    if version is None:
        raise err(*NOT_FOUND)
    storage = request.app.state.storage
    if not storage.exists(version.storage_key):
        raise err("FILE_MISSING", "原文件暂不可用，请联系管理员检查存储恢复。", 503)
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise err("IMAGE_UNAVAILABLE", "服务端未安装页面渲染依赖。", 503) from exc
    try:
        pdf = pdfium.PdfDocument(storage.path_for(version.storage_key))
        page = pdf[int(payload["page_no"]) - 1]
        image = page.render(scale=2.0).to_pil()
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=True)
    except Exception as exc:
        raise err("IMAGE_UNAVAILABLE", "引用页渲染失败，请下载原 PDF 查看。", 503) from exc
    return Response(
        content=buffer.getvalue(),
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.post("/courses/{course_id}/search", dependencies=[Depends(require_csrf)])
async def debug_search(
    course_id: uuid.UUID,
    payload: SearchRequest,
    ctx: CurrentUser,
    db: DbSession,
    settings: SettingsDep,
) -> dict:
    membership = await require_member(course_id, ctx, db)
    if membership.role != MemberRole.teacher:
        raise err(*FORBIDDEN)
    course = await require_course(course_id, ctx, db)
    index = await active_index(db, course)
    if index is None:
        raise err(*NO_PUBLISHED_INDEX)
    result = await retrieve(db, index=index, question=payload.question, settings=settings)
    return {
        "index_id": str(index.id),
        "query_tokens": result.query_tokens,
        "bm25_count": result.bm25_count,
        "vector_count": result.vector_count,
        "has_lexical_support": result.has_lexical_support,
        "items": [
            {
                "chunk_id": str(item.chunk_id),
                "document_id": str(item.document_id),
                "document_title": item.document_title,
                "version_no": item.version_no,
                "page_no": item.page_no,
                "heading_path": item.heading_path,
                "text": item.text,
                "bm25_rank": item.bm25_rank,
                "vector_rank": item.vector_rank,
                "bm25_score": round(item.bm25_score, 6),
                "vector_score": round(item.vector_score, 6),
                "rrf_score": round(item.rrf_score, 6),
            }
            for item in result.candidates[:20]
        ],
    }


@router.get("/messages/{message_id}")
async def get_message(message_id: uuid.UUID, ctx: CurrentUser, db: DbSession) -> dict:
    message = await db.get(QaMessage, message_id)
    if message is None or message.user_id != ctx.user_id:
        raise err(*NOT_FOUND)
    return {"message": await message_payload(db, message)}
