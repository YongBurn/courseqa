"""生成后 claim 级引用支持校验。

不是独立 NLI 模型，而是用当前嵌入模型计算 claim 与引用原文的余弦相似度，
作为可复现的语义支持下限；阈值需在开发集上确定，不能宣称它是通用事实核查。
"""

from __future__ import annotations

import re

import numpy as np

from courseqa.config import Settings
from courseqa.domains.ingestion.embeddings import build_provider, embed_texts
from courseqa.domains.ingestion.text import tokenize
from courseqa.domains.qa.citations import CitationDraft


def _special_terms(text: str) -> set[str]:
    terms = {
        term.casefold()
        for term in re.findall(r"[A-Za-z]+\d+|\b\d+\b", text)
    }
    return {term for term in terms if len(term) >= 2}


def check_claim_support(
    drafts: list[CitationDraft], settings: Settings, *, strict: bool = True
) -> tuple[float, list[dict[str, float | int | str]]]:
    if not drafts:
        return 0.0, []
    provider = build_provider(settings)
    claims = [draft.claim_text for draft in drafts]
    quotes = [draft.quote for draft in drafts]
    vectors = embed_texts(provider, claims + quotes, settings.embedding_dim)
    claim_vectors = np.asarray(vectors[: len(claims)], dtype=np.float64)
    quote_vectors = np.asarray(vectors[len(claims) :], dtype=np.float64)
    norms = np.linalg.norm(claim_vectors, axis=1) * np.linalg.norm(quote_vectors, axis=1)
    sims = np.divide(
        (claim_vectors * quote_vectors).sum(axis=1),
        norms,
        out=np.zeros(len(claims)),
        where=norms > 0,
    )
    details = []
    for index, score in enumerate(sims):
        claim_tokens = set(tokenize(claims[index]))
        quote_tokens = set(tokenize(quotes[index]))
        lexical = (
            len(claim_tokens & quote_tokens) / len(claim_tokens) if claim_tokens else 0.0
        )
        missing = sorted(_special_terms(claims[index]) - _special_terms(quotes[index]))
        semantic_ok = bool(score >= settings.claim_support_min_similarity)
        supported = semantic_ok and not missing
        if strict:
            supported = supported and lexical >= 0.15
        details.append(
            {
                "claim_index": index,
                "similarity": round(float(score), 4),
                "lexical_coverage": round(lexical, 4),
                "missing_terms": missing,
                "supported": supported,
            }
        )
    supported = sum(1 for item in details if item["supported"])
    return supported / len(details), details
