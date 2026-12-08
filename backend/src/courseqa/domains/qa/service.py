"""问答编排：固定快照、授权检索、证据约束生成、引用校验与历史持久化。"""

from __future__ import annotations

import time
import uuid
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from courseqa.config import Settings
from courseqa.domains.audit import service as audit
from courseqa.domains.ingestion.embeddings import embedding_config
from courseqa.domains.ingestion.text import tokenize
from courseqa.domains.qa.citations import CitationValidationError, build_citations
from courseqa.domains.qa.conflicts import detect_evidence_conflicts
from courseqa.domains.qa.context import build_turn_context
from courseqa.domains.qa.extractive import (
    is_explanation_request,
    is_original_request,
    select_extractive_answer,
)
from courseqa.domains.qa.providers import (
    GenerationError,
    GenerationTimeout,
    get_provider,
)
from courseqa.domains.qa.support import check_claim_support
from courseqa.domains.retrieval.service import retrieve_multi
from courseqa.errors import (
    EVIDENCE_REVOKED,
    EXTERNAL_PROCESSING_DENIED,
    IDEMPOTENCY_CONFLICT,
    INVALID_CITATION,
    MODEL_FAILED,
    MODEL_TIMEOUT,
    NO_PUBLISHED_INDEX,
    NOT_FOUND,
    QUESTION_TOO_LONG,
    RATE_LIMITED,
    err,
)
from courseqa.infrastructure.orm import (
    Chunk,
    Citation,
    Course,
    CourseMember,
    Document,
    DocumentStatus,
    DocumentVersion,
    IndexBuild,
    MemberRole,
    MessageRole,
    MessageState,
    QaMessage,
    QaSession,
    User,
    VersionStatus,
)

_RATE_WINDOW = 60.0
_rate_buckets: dict[uuid.UUID, list[float]] = defaultdict(list)


def check_question_rate(user_id: uuid.UUID, settings: Settings) -> None:
    now = time.monotonic()
    bucket = [stamp for stamp in _rate_buckets[user_id] if now - stamp < _RATE_WINDOW]
    if len(bucket) >= settings.qa_rate_per_minute:
        raise err(*RATE_LIMITED)
    bucket.append(now)
    _rate_buckets[user_id] = bucket
    if len(_rate_buckets) > 2048:
        # 清理长时间未提问的用户，避免内存字典无界增长（单进程限流的已知边界）。
        for stale_user in [
            key
            for key, stamps in _rate_buckets.items()
            if not stamps or now - stamps[-1] >= _RATE_WINDOW
        ]:
            _rate_buckets.pop(stale_user, None)


def now() -> datetime:
    return datetime.now(UTC)


async def active_index(db: AsyncSession, course: Course) -> IndexBuild | None:
    if course.active_index_id is None:
        return None
    return (
        await db.execute(select(IndexBuild).where(IndexBuild.id == course.active_index_id))
    ).scalar_one_or_none()


async def get_owned_session(
    db: AsyncSession, *, session_id: uuid.UUID, user_id: uuid.UUID, course_id: uuid.UUID | None = None
) -> QaSession:
    conditions = [
        QaSession.id == session_id,
        QaSession.user_id == user_id,
        QaSession.deleted_at.is_(None),
    ]
    if course_id is not None:
        conditions.append(QaSession.course_id == course_id)
    row = (await db.execute(select(QaSession).where(*conditions))).scalar_one_or_none()
    if row is None:
        raise err(*NOT_FOUND)
    return row


async def create_session(db: AsyncSession, *, course: Course, user_id: uuid.UUID) -> QaSession:
    row = QaSession(course_id=course.id, user_id=user_id)
    db.add(row)
    await db.flush()
    return row


async def list_sessions(
    db: AsyncSession,
    *,
    course_id: uuid.UUID,
    user_id: uuid.UUID,
    limit: int,
    cursor: tuple[datetime, uuid.UUID] | None,
) -> list[QaSession]:
    conditions = [
        QaSession.course_id == course_id,
        QaSession.user_id == user_id,
        QaSession.deleted_at.is_(None),
    ]
    if cursor is not None:
        created_at, row_id = cursor
        conditions.append(
            (QaSession.created_at < created_at)
            | ((QaSession.created_at == created_at) & (QaSession.id < row_id))
        )
    return list(
        (
            await db.execute(
                select(QaSession)
                .where(*conditions)
                .order_by(QaSession.created_at.desc(), QaSession.id.desc())
                .limit(limit)
            )
        ).scalars()
    )


async def delete_session(db: AsyncSession, session: QaSession) -> None:
    session.deleted_at = now()


async def _save_message(
    db: AsyncSession,
    *,
    session: QaSession,
    user_id: uuid.UUID,
    state: MessageState,
    content: str,
    index_id: uuid.UUID | None,
    missing_information: str | None = None,
    error_code: str | None = None,
    run_config: dict | None = None,
    elapsed_ms: int | None = None,
    reply_to_id: uuid.UUID | None = None,
    idempotency_key: uuid.UUID | None = None,
) -> QaMessage:
    row = QaMessage(
        session_id=session.id,
        user_id=user_id,
        course_id=session.course_id,
        index_id=index_id,
        role=MessageRole.assistant,
        state=state,
        content=content,
        missing_information=missing_information,
        error_code=error_code,
        run_config=run_config,
        elapsed_ms=elapsed_ms,
        reply_to_id=reply_to_id,
        idempotency_key=idempotency_key,
        created_at=now(),
    )
    db.add(row)
    await db.flush()
    session.last_message_at = now()
    return row


async def _find_existing_answer(
    db: AsyncSession, *, user_id: uuid.UUID, key: uuid.UUID
) -> QaMessage | None:
    user_message = (
        await db.execute(
            select(QaMessage).where(
                QaMessage.user_id == user_id,
                QaMessage.idempotency_key == key,
                QaMessage.role == MessageRole.user,
            )
        )
    ).scalar_one_or_none()
    if user_message is None:
        return None
    answer = (
        await db.execute(
            select(QaMessage).where(
                QaMessage.reply_to_id == user_message.id,
                QaMessage.role == MessageRole.assistant,
            )
        )
    ).scalar_one_or_none()
    if answer is None:
        raise err(*IDEMPOTENCY_CONFLICT)
    return answer


async def submit_question(
    db: AsyncSession,
    *,
    user: User,
    course: Course,
    session: QaSession,
    question: str,
    idempotency_key: uuid.UUID,
    settings: Settings,
    request_id: str | None,
) -> dict:
    question = question.strip()
    if not question or len(question) > settings.question_max_chars:
        raise err(*QUESTION_TOO_LONG)
    existing = await _find_existing_answer(db, user_id=user.id, key=idempotency_key)
    if existing is not None:
        return await message_payload(db, existing)
    check_question_rate(user.id, settings)

    index = await active_index(db, course)
    if index is None:
        raise err(*NO_PUBLISHED_INDEX)

    started = time.monotonic()
    user_message = QaMessage(
        session_id=session.id,
        user_id=user.id,
        course_id=course.id,
        index_id=index.id,
        role=MessageRole.user,
        content=question,
        idempotency_key=idempotency_key,
        created_at=now(),
    )
    db.add(user_message)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        duplicate = await _find_existing_answer(db, user_id=user.id, key=idempotency_key)
        if duplicate is not None:
            return await message_payload(db, duplicate)
        raise err(*IDEMPOTENCY_CONFLICT)

    provider = get_provider(settings)
    history = await build_turn_context(
        db,
        session_id=session.id,
        current_question=question,
        exclude_message_id=user_message.id,
        max_points=settings.conversation_context_max_points,
        max_chars=settings.conversation_context_max_chars,
    )
    queries = [question]
    rewrite = getattr(provider, "rewrite", None)
    if settings.query_rewrite_enabled and rewrite is not None:
        try:
            queries = await rewrite(
                question, settings.query_rewrite_max_queries, context=history
            )
        except TypeError:
            queries = await rewrite(question, settings.query_rewrite_max_queries)
    result = await retrieve_multi(db, index=index, queries=queries, settings=settings)
    conflicts = (
        detect_evidence_conflicts(result.evidence)
        if settings.conflict_detection_enabled
        else []
    )
    evidence_tokens: set[str] = set()
    for item in result.evidence:
        evidence_tokens.update(tokenize(item.text))
    query_token_sets = [set(tokenize(query)) for query in queries]
    sufficiency_coverage = max(
        (
            len(tokens & evidence_tokens) / len(tokens)
            for tokens in query_token_sets
            if tokens
        ),
        default=0.0,
    )
    answer_style = "explain" if is_explanation_request(question) else "default"
    generation_question = queries[0] if settings.query_rewrite_enabled and queries else question
    if answer_style == "explain":
        generation_question = f"请用简单语言解释：{generation_question}"
        if history:
            generation_question += f"\n上一轮要点：{history[:600]}"
    base_config = {
        "index_id": str(index.id),
        "index_chunk_count": index.chunk_count,
        "retrieval": {
            "bm25_top_k": settings.bm25_top_k,
            "vector_top_k": settings.vector_top_k,
            "rrf_constant": settings.rrf_constant,
            "final_top_k": settings.final_top_k,
            "queries": queries,
            "sufficiency_coverage": round(sufficiency_coverage, 4),
            "bm25_hits": result.bm25_count,
            "vector_hits": result.vector_count,
            "conflicts": conflicts,
            "selected": [
                {
                    "label": f"E{position}",
                    "chunk_id": str(item.chunk_id),
                    "version_id": str(item.version_id),
                    "page_no": item.page_no,
                    "bm25_rank": item.bm25_rank,
                    "vector_rank": item.vector_rank,
                    "rrf_score": round(item.rrf_score, 6),
                }
                for position, item in enumerate(result.evidence, start=1)
            ],
        },
        "embedding": embedding_config(settings),
        "generation": {
            "backend": settings.generation_backend,
            "model": settings.generation_model or "fake-extractive-v1",
            "endpoint_mode": settings.model_endpoint_mode,
        },
        "strategies": {
            "answer_style": answer_style,
            "query_rewrite": settings.query_rewrite_enabled,
            "sufficiency": settings.sufficiency_enabled,
            "claim_support": settings.claim_support_enabled,
        },
    }

    if conflicts:
        answer = await _save_message(
            db,
            session=session,
            user_id=user.id,
            state=MessageState.refused,
            content="检索到的资料片段存在相互矛盾的说法，暂不生成单一结论。",
            missing_information="请核对下方冲突片段，或联系教师确认资料版本后再问。",
            error_code="EVIDENCE_CONFLICT",
            index_id=index.id,
            reply_to_id=user_message.id,
            run_config=base_config,
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )
        await db.commit()
        return await message_payload(db, answer)

    insufficient = settings.sufficiency_enabled and sufficiency_coverage < settings.sufficiency_min_coverage
    if not result.evidence or not result.has_lexical_support or insufficient:
        answer = await _save_message(
            db,
            session=session,
            user_id=user.id,
            state=MessageState.refused,
            content="现有课程资料不足以回答这个问题。",
            missing_information=(
                "候选证据未覆盖问题中的关键点，可补充问题或联系教师补充资料。"
                if insufficient
                else "课程资料中未检索到与该问题直接相关的证据，可补充问题或联系教师补充资料。"
            ),
            index_id=index.id,
            reply_to_id=user_message.id,
            run_config=base_config,
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )
        await db.commit()
        return await message_payload(db, answer)

    if settings.model_endpoint_mode == "external" and any(
        not item.external_processing_allowed for item in result.evidence
    ):
        audit.record(
            db,
            action="external_processing_blocked",
            user_id=user.id,
            course_id=course.id,
            object_type="index",
            object_id=index.id,
            request_id=request_id,
            detail={"endpoint_mode": settings.model_endpoint_mode},
        )
        answer = await _save_message(
            db,
            session=session,
            user_id=user.id,
            state=MessageState.failed,
            content="所选证据包含不允许发送到外部模型端点的资料。",
            error_code="EXTERNAL_PROCESSING_DENIED",
            index_id=index.id,
            reply_to_id=user_message.id,
            run_config=base_config,
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )
        await db.commit()
        raise err(*EXTERNAL_PROCESSING_DENIED)

    extracted_answer = None
    extraction_reason = "explain_intent" if answer_style == "explain" else "disabled"
    if (
        settings.extractive_first_enabled
        and answer_style != "explain"
        and is_original_request(question)
    ):
        extracted_answer, extraction_reason = await select_extractive_answer(
            provider,
            question=generation_question,
            evidence=result.evidence,
            max_spans=settings.extractive_max_spans,
        )
    answer_payload = None
    for attempt in range(2):
        try:
            if extracted_answer is not None:
                generated = extracted_answer
            elif answer_style == "explain":
                try:
                    generated = await provider.generate(
                        generation_question, result.evidence, style="explain"
                    )
                except TypeError:
                    generated = await provider.generate(generation_question, result.evidence)
            else:
                generated = await provider.generate(generation_question, result.evidence)
        except GenerationTimeout:
            failed = await _save_message(
                db,
                session=session,
                user_id=user.id,
                state=MessageState.failed,
                content="生成服务响应超时，请稍后在历史中查看状态后重试。",
                error_code="MODEL_TIMEOUT",
                index_id=index.id,
                reply_to_id=user_message.id,
                run_config=base_config,
                elapsed_ms=int((time.monotonic() - started) * 1000),
            )
            await db.commit()
            _ = failed
            raise err(*MODEL_TIMEOUT)
        except GenerationError:
            failed = await _save_message(
                db,
                session=session,
                user_id=user.id,
                state=MessageState.failed,
                content="生成服务输出不符合契约，请联系部署者检查模型端点。",
                error_code="MODEL_FAILED",
                index_id=index.id,
                reply_to_id=user_message.id,
                run_config=base_config,
                elapsed_ms=int((time.monotonic() - started) * 1000),
            )
            await db.commit()
            _ = failed
            raise err(*MODEL_FAILED)
        if generated.status == "insufficient_evidence":
            refused = await _save_message(
                db,
                session=session,
                user_id=user.id,
                state=MessageState.refused,
                content="现有课程资料不足以回答这个问题。",
                missing_information=generated.missing_information,
                index_id=index.id,
                reply_to_id=user_message.id,
                run_config=base_config,
                elapsed_ms=int((time.monotonic() - started) * 1000),
            )
            await db.commit()
            return await message_payload(db, refused)
        try:
            drafts = build_citations(
                answer=generated, evidence=result.evidence, question=question
            )
            if settings.claim_support_enabled:
                support_rate, support_details = check_claim_support(drafts, settings, strict=answer_style != "explain")
                if support_rate < 1.0:
                    raise CitationValidationError("引用存在，但语义支持不足")
        except CitationValidationError:
            if attempt == 0:
                continue
            failed = await _save_message(
                db,
                session=session,
                user_id=user.id,
                state=MessageState.failed,
                content="回答引用校验未通过，本次回答不可用，请重试。",
                error_code="INVALID_CITATION",
                index_id=index.id,
                reply_to_id=user_message.id,
                run_config=base_config,
                elapsed_ms=int((time.monotonic() - started) * 1000),
            )
            await db.commit()
            _ = failed
            raise err(*INVALID_CITATION)
        answer_payload = (generated, drafts)
        break

    if answer_payload is None:  # pragma: no cover - 循环成功时必然赋值
        raise err("INTERNAL_ERROR", "回答生成未产生结果。", 500)
    generated, drafts = answer_payload
    content = "\n\n".join(claim.text for claim in generated.claims)
    run_config = dict(base_config)
    if extracted_answer is not None:
        run_config["generation"].update(
            {"backend": "extractive", "model": "quote-selector", "attempts": 1}
        )
        run_config["extraction"] = {
            "used": True,
            "reason": extraction_reason,
            "spans": len(extracted_answer.claims),
        }
    else:
        run_config["generation"].update(
            {"backend": provider.name, "model": provider.model, "attempts": attempt + 1}
        )
        run_config["extraction"] = {"used": False, "reason": extraction_reason}
    if settings.claim_support_enabled:
        run_config["citation_support"] = {
            "supported_rate": round(support_rate, 4),
            "details": support_details,
        }
    elapsed_ms = int((time.monotonic() - started) * 1000)
    answer = await _save_message(
        db,
        session=session,
        user_id=user.id,
        state=MessageState.answered,
        content=content,
        index_id=index.id,
        run_config=run_config,
        elapsed_ms=elapsed_ms,
        reply_to_id=user_message.id,
    )
    for draft in drafts:
        db.add(
            Citation(
                message_id=answer.id,
                claim_no=draft.claim_no,
                label=draft.label,
                chunk_id=draft.chunk_id,
                version_id=draft.version_id,
                document_id=draft.document_id,
                document_title=draft.document_title,
                page_no=draft.page_no,
                quote=draft.quote,
                quote_start=draft.quote_start,
                quote_end=draft.quote_end,
            )
        )
    await db.commit()

    # 返回前复核成员与证据状态：期间发生撤销则隐藏内容并提示权限变化。
    membership = (
        await db.execute(
            select(CourseMember).where(
                CourseMember.course_id == course.id, CourseMember.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    doc_rows = (
        await db.execute(
            select(Document.id, Document.status).where(
                Document.id.in_({draft.document_id for draft in drafts})
            )
        )
    ).all()
    if membership is None or any(status != DocumentStatus.active for _, status in doc_rows):
        answer.state = MessageState.failed
        answer.error_code = "EVIDENCE_REVOKED"
        answer.content = "回答所依据的资料已被撤销或你的权限已变化，内容不可访问。"
        await db.commit()
        raise err(*EVIDENCE_REVOKED)

    return await message_payload(db, answer)


async def _visible_citations(db: AsyncSession, message_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[Citation]]:
    if not message_ids:
        return {}
    rows = (
        await db.execute(
            select(Citation).where(Citation.message_id.in_(message_ids)).order_by(Citation.claim_no)
        )
    ).scalars()
    grouped: dict[uuid.UUID, list[Citation]] = defaultdict(list)
    for row in rows:
        grouped[row.message_id].append(row)
    return grouped


async def _revoked_documents(db: AsyncSession, citations: list[Citation]) -> set[uuid.UUID]:
    """批量判断引用指向的资料/版本是否仍为 active/ready，返回已撤销的 document_id。"""
    if not citations:
        return set()
    document_ids = {item.document_id for item in citations}
    version_ids = {item.version_id for item in citations}
    rows = (
        await db.execute(
            select(Document.id, DocumentVersion.id, Document.status, DocumentVersion.status)
            .select_from(Document)
            .join(DocumentVersion, DocumentVersion.document_id == Document.id)
            .where(Document.id.in_(document_ids), DocumentVersion.id.in_(version_ids))
        )
    ).all()
    valid = {
        (row[0], row[1])
        for row in rows
        if row[2] == DocumentStatus.active and row[3] == VersionStatus.ready
    }
    return {
        item.document_id
        for item in citations
        if (item.document_id, item.version_id) not in valid
    }


def _citation_payload(citation: Citation, version_no: int | None = None) -> dict:
    return {
        "citation_id": str(citation.id),
        "claim_no": citation.claim_no,
        "label": citation.label,
        "document_id": str(citation.document_id),
        "document_title": citation.document_title,
        "version_id": str(citation.version_id),
        "version_no": version_no,
        "page_no": citation.page_no,
        "quote": citation.quote,
        "quote_start": citation.quote_start,
        "quote_end": citation.quote_end,
        "source_url": f"/api/v1/versions/{citation.version_id}/file#page={citation.page_no}",
    }


def _message_payload_sync(
    message: QaMessage,
    citations: list[Citation],
    redacted: bool,
    version_numbers: dict[uuid.UUID, int],
) -> dict:
    return {
        "message_id": str(message.id),
        "session_id": str(message.session_id),
        "role": message.role.value,
        "state": message.state.value if message.state else None,
        "content": "回答所依据的资料已被撤销或权限已变化，内容不可访问。"
        if redacted
        else message.content,
        "missing_information": message.missing_information,
        "error_code": message.error_code,
        "index_id": str(message.index_id) if message.index_id else None,
        "elapsed_ms": message.elapsed_ms,
        "created_at": message.created_at.isoformat(),
        "citations": []
        if redacted
        else [_citation_payload(item, version_numbers.get(item.version_id)) for item in citations],
        "redacted": redacted,
    }


async def message_payload(db: AsyncSession, message: QaMessage) -> dict:
    citations = (await _visible_citations(db, [message.id])).get(message.id, [])
    revoked = (
        bool(await _revoked_documents(db, citations))
        if message.state == MessageState.answered
        else False
    )
    version_numbers: dict[uuid.UUID, int] = {}
    if citations:
        version_numbers = {
            row[0]: row[1]
            for row in (
                await db.execute(
                    select(DocumentVersion.id, DocumentVersion.version_no).where(
                        DocumentVersion.id.in_({item.version_id for item in citations})
                    )
                )
            ).all()
        }
    return _message_payload_sync(message, citations, revoked, version_numbers)


async def list_messages(db: AsyncSession, session: QaSession) -> list[dict]:
    rows = list(
        (
            await db.execute(
                select(QaMessage)
                .where(QaMessage.session_id == session.id)
                .order_by(QaMessage.created_at, QaMessage.id)
            )
        ).scalars()
    )
    if not rows:
        return []
    citations_by_message = await _visible_citations(db, [row.id for row in rows])
    all_citations = [item for items in citations_by_message.values() for item in items]
    revoked_docs = await _revoked_documents(db, all_citations)
    version_numbers: dict[uuid.UUID, int] = {}
    version_ids = {item.version_id for item in all_citations}
    if version_ids:
        version_numbers = {
            row[0]: row[1]
            for row in (
                await db.execute(
                    select(DocumentVersion.id, DocumentVersion.version_no).where(
                        DocumentVersion.id.in_(version_ids)
                    )
                )
            ).all()
        }
    payloads: list[dict] = []
    for row in rows:
        citations = citations_by_message.get(row.id, [])
        redacted = row.state == MessageState.answered and any(
            item.document_id in revoked_docs for item in citations
        )
        payloads.append(_message_payload_sync(row, citations, redacted, version_numbers))
    return payloads


async def citation_payload_for_viewer(
    db: AsyncSession, *, citation_id: uuid.UUID, viewer: User, membership_role: MemberRole
) -> dict:
    row = (
        await db.execute(
            select(Citation, QaMessage, QaSession)
            .join(QaMessage, QaMessage.id == Citation.message_id)
            .join(QaSession, QaSession.id == QaMessage.session_id)
            .where(Citation.id == citation_id)
        )
    ).first()
    if row is None:
        raise err(*NOT_FOUND)
    citation, message, session = row
    if message.user_id != viewer.id and membership_role != MemberRole.teacher:
        raise err(*NOT_FOUND)
    document = (
        await db.execute(select(Document).where(Document.id == citation.document_id))
    ).scalar_one_or_none()
    version = (
        await db.execute(select(DocumentVersion).where(DocumentVersion.id == citation.version_id))
    ).scalar_one_or_none()
    if (
        document is None
        or version is None
        or document.status != DocumentStatus.active
        or version.status != VersionStatus.ready
    ):
        raise err(*EVIDENCE_REVOKED)
    chunk = (
        await db.execute(select(Chunk).where(Chunk.id == citation.chunk_id))
    ).scalar_one_or_none()
    if chunk is None or chunk.text[citation.quote_start : citation.quote_end] != citation.quote:
        raise err(*EVIDENCE_REVOKED)
    _ = session
    payload = _citation_payload(citation, version.version_no)
    payload["question"] = (
        await db.execute(
            select(QaMessage.content).where(QaMessage.id == message.reply_to_id)
        )
    ).scalar_one_or_none()
    payload["answer"] = message.content
    return payload


async def create_message_failed_for_orphans(db: AsyncSession) -> int:
    """清理崩溃遗留：用户消息已有幂等键但超过 10 分钟没有回答，补记 failed。"""
    from datetime import timedelta

    cutoff = now() - timedelta(minutes=10)
    users = list(
        (
            await db.execute(
                select(QaMessage).where(
                    QaMessage.role == MessageRole.user,
                    QaMessage.idempotency_key.is_not(None),
                    QaMessage.created_at < cutoff,
                )
            )
        ).scalars()
    )
    count = 0
    for message in users:
        reply = (
            await db.execute(
                select(QaMessage.id).where(QaMessage.reply_to_id == message.id)
            )
        ).scalar_one_or_none()
        if reply is None:
            db.add(
                QaMessage(
                    session_id=message.session_id,
                    user_id=message.user_id,
                    course_id=message.course_id,
                    index_id=message.index_id,
                    role=MessageRole.assistant,
                    state=MessageState.failed,
                    content="处理过程中断，请重新提问。",
                    error_code="INTERRUPTED",
                    reply_to_id=message.id,
                )
            )
            count += 1
    await db.commit()
    return count
