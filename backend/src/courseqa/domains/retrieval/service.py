"""混合检索：同一授权快照内执行 BM25 与向量检索，RRF 融合并约束上下文预算。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from courseqa.config import Settings
from courseqa.domains.ingestion.embeddings import build_provider, embed_texts
from courseqa.domains.ingestion.text import tokenize
from courseqa.domains.retrieval.bm25 import Bm25Index
from courseqa.domains.retrieval.fusion import fuse_detailed
from courseqa.errors import err
from courseqa.infrastructure.orm import (
    Chunk,
    Document,
    DocumentStatus,
    DocumentVersion,
    IndexBuild,
    VersionStatus,
)


@dataclass
class Evidence:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    version_id: uuid.UUID
    document_title: str
    version_no: int
    page_no: int
    heading_path: str
    text: str
    content_hash: str
    token_count: int
    external_processing_allowed: bool = False
    bm25_rank: int | None = None
    vector_rank: int | None = None
    bm25_score: float = 0.0
    vector_score: float = 0.0
    rrf_score: float = 0.0


@dataclass
class RetrievalResult:
    evidence: list[Evidence] = field(default_factory=list)
    candidates: list[Evidence] = field(default_factory=list)
    query_tokens: list[str] = field(default_factory=list)
    bm25_count: int = 0
    vector_count: int = 0
    embedding_model: str = ""
    embedding_revision: str = ""
    bm25_ids: list[uuid.UUID] = field(default_factory=list)
    vector_ids: list[uuid.UUID] = field(default_factory=list)
    all_by_id: dict[uuid.UUID, Evidence] = field(default_factory=dict)

    @property
    def has_lexical_support(self) -> bool:
        return any(item.bm25_rank is not None for item in self.evidence)


async def _load_chunks(
    db: AsyncSession, index: IndexBuild
) -> list[tuple[Chunk, DocumentVersion, Document]]:
    version_ids = [uuid.UUID(str(v)) for v in (index.version_ids or [])]
    if not version_ids:
        return []
    rows = (
        await db.execute(
            select(Chunk, DocumentVersion, Document)
            .join(DocumentVersion, DocumentVersion.id == Chunk.version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(
                Chunk.version_id.in_(version_ids),
                Document.status == DocumentStatus.active,
                DocumentVersion.status == VersionStatus.ready,
            )
        )
    ).all()
    return [(row[0], row[1], row[2]) for row in rows]


async def retrieve(
    db: AsyncSession, *, index: IndexBuild, question: str, settings: Settings
) -> RetrievalResult:
    query_tokens = list(tokenize(question))
    if not query_tokens:
        return RetrievalResult(query_tokens=query_tokens)
    rows = await _load_chunks(db, index)
    if not rows:
        return RetrievalResult(query_tokens=query_tokens)

    provider = build_provider(settings)
    for chunk, _, _ in rows[:1]:
        if (
            chunk.embedding_model != provider.model
            or chunk.embedding_revision != provider.revision
            or len(chunk.embedding) != settings.embedding_dim
        ):
            raise err(
                "EMBEDDING_MISMATCH",
                "索引使用的嵌入模型版本与当前配置不一致，请重建索引。",
                409,
            )

    by_id: dict[uuid.UUID, Evidence] = {}
    for chunk, version, document in rows:
        by_id[chunk.id] = Evidence(
            chunk_id=chunk.id,
            document_id=document.id,
            version_id=version.id,
            document_title=document.title,
            version_no=version.version_no,
            page_no=chunk.page_no,
            heading_path=chunk.heading_path or "",
            text=chunk.text,
            content_hash=chunk.content_hash,
            token_count=chunk.token_count,
            external_processing_allowed=document.external_processing_allowed,
        )

    bm25 = Bm25Index([(chunk.id, chunk.text) for chunk, _, _ in rows])
    bm25_hits = bm25.search(question, settings.bm25_top_k)
    for hit in bm25_hits:
        by_id[hit.chunk_id].bm25_score = hit.score

    query_vector = np.asarray(
        embed_texts(provider, [question], settings.embedding_dim)[0], dtype=np.float64
    )
    matrix = np.asarray([chunk.embedding for chunk, _, _ in rows], dtype=np.float64)
    norms = np.linalg.norm(matrix, axis=1) * (np.linalg.norm(query_vector) or 1.0)
    sims = np.divide(matrix @ query_vector, norms, out=np.zeros(len(rows)), where=norms > 0)
    order = np.argsort(-sims, kind="stable")[: settings.vector_top_k]
    vector_hits: list[uuid.UUID] = []
    for position in order:
        chunk = rows[int(position)][0]
        by_id[chunk.id].vector_score = float(sims[int(position)])
        vector_hits.append(chunk.id)

    fused = fuse_detailed(
        [[hit.chunk_id for hit in bm25_hits], vector_hits],
        constant=settings.rrf_constant,
    )
    candidates: list[Evidence] = []
    for chunk_id, score, lanes in fused:
        item = by_id[chunk_id]
        item.rrf_score = score
        item.bm25_rank = lanes[0]
        item.vector_rank = lanes[1]
        candidates.append(item)

    selected: list[Evidence] = []
    seen_hashes: set[str] = set()
    per_page: dict[tuple[uuid.UUID, int], int] = {}
    for item in candidates:
        if item.content_hash in seen_hashes:
            continue
        key = (item.document_id, item.page_no)
        if per_page.get(key, 0) >= 2:
            continue
        seen_hashes.add(item.content_hash)
        per_page[key] = per_page.get(key, 0) + 1
        selected.append(item)
        if len(selected) >= settings.final_top_k:
            break
    return RetrievalResult(
        evidence=selected,
        candidates=candidates[:50],
        query_tokens=query_tokens,
        bm25_count=len(bm25_hits),
        vector_count=len(vector_hits),
        embedding_model=provider.model,
        embedding_revision=provider.revision,
        bm25_ids=[hit.chunk_id for hit in bm25_hits],
        vector_ids=vector_hits,
        all_by_id=by_id,
    )


async def retrieve_multi(
    db: AsyncSession,
    *,
    index: IndexBuild,
    queries: list[str],
    settings: Settings,
) -> RetrievalResult:
    """多查询检索：每个查询独立召回，按 RRF 合并后取最终证据。"""
    unique = [query.strip() for query in queries if query and query.strip()][:5]
    if not unique:
        return RetrievalResult()
    if len(unique) == 1:
        return await retrieve(db, index=index, question=unique[0], settings=settings)

    results = [await retrieve(db, index=index, question=query, settings=settings) for query in unique]
    merged: dict[uuid.UUID, Evidence] = {}
    scores: dict[uuid.UUID, float] = {}
    for result in results:
        for rank, item in enumerate(result.evidence, start=1):
            merged.setdefault(item.chunk_id, item)
            scores[item.chunk_id] = scores.get(item.chunk_id, 0.0) + 1.0 / (
                settings.rrf_constant + rank
            )
    ordered = sorted(merged.values(), key=lambda item: scores[item.chunk_id], reverse=True)
    evidence = ordered[: settings.final_top_k]
    query_tokens: list[str] = []
    for result in results:
        query_tokens.extend(result.query_tokens)
    return RetrievalResult(
        evidence=evidence,
        candidates=ordered,
        query_tokens=list(dict.fromkeys(query_tokens)),
        bm25_count=sum(result.bm25_count for result in results),
        vector_count=sum(result.vector_count for result in results),
        embedding_model=results[0].embedding_model,
        embedding_revision=results[0].embedding_revision,
        bm25_ids=[chunk_id for result in results for chunk_id in result.bm25_ids],
        vector_ids=[chunk_id for result in results for chunk_id in result.vector_ids],
        all_by_id={chunk_id: item for result in results for chunk_id, item in result.all_by_id.items()},
    )
