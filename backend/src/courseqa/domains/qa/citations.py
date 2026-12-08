"""引用构建与校验：编号只能来自本次证据，摘录必须等于片段真实子串。

结构校验证明出处存在，不证明语义支持；语义正确性由离线/人工评测另行判断。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from courseqa.domains.ingestion.text import split_sentences, tokenize
from courseqa.domains.qa.providers import GeneratedAnswer, evidence_labels
from courseqa.domains.retrieval.service import Evidence
from courseqa.errors import INVALID_CITATION, err

_LABEL_RE = re.compile(r"^E([1-9][0-9]*)$")
MAX_QUOTE_CHARS = 400


@dataclass(frozen=True)
class CitationDraft:
    claim_no: int
    label: str
    chunk_id: object
    version_id: object
    document_id: object
    document_title: str
    page_no: int
    quote: str
    quote_start: int
    quote_end: int
    claim_text: str


class CitationValidationError(Exception):
    pass


def _select_quote(text: str, question: str, claim: str) -> tuple[str, int, int]:
    sentences = split_sentences(text) or [text]
    claim_tokens = set(tokenize(claim))
    query_tokens = set(tokenize(question)) | claim_tokens
    # 不能按“句长归一化”选，否则短句“因此……”会压过包含 C2/DAC 等关键词的长句。
    # 优先覆盖 claim 中的关键词，再比较绝对重合数。
    def score(sentence: str) -> tuple[float, int, int]:
        sentence_tokens = set(tokenize(sentence))
        claim_cover = (
            len(claim_tokens & sentence_tokens) / len(claim_tokens) if claim_tokens else 0.0
        )
        return (
            claim_cover,
            len(query_tokens & sentence_tokens),
            -abs(len(sentence) - 120),
        )

    best = max(sentences, key=score)
    best = best.strip()
    if len(best) > MAX_QUOTE_CHARS:
        best = best[:MAX_QUOTE_CHARS]
    start = text.find(best)
    if start < 0:
        best = text[:MAX_QUOTE_CHARS]
        start = text.find(best)
    if start < 0:
        start = 0
        best = text[:1]
    return best, start, start + len(best)


def build_citations(
    *, answer: GeneratedAnswer, evidence: list[Evidence], question: str
) -> list[CitationDraft]:
    if answer.status == "insufficient_evidence":
        if answer.claims:
            raise CitationValidationError("拒答不应包含事实断言")
        return []
    if not answer.claims:
        raise CitationValidationError("回答缺少断言")
    by_label = evidence_labels(evidence)
    drafts: list[CitationDraft] = []
    seen: set[tuple[int, object]] = set()
    for claim_no, claim in enumerate(answer.claims, start=1):
        if not claim.evidence_ids:
            raise CitationValidationError("事实断言缺少证据编号")
        for raw_label in claim.evidence_ids:
            label = raw_label.strip()
            if not _LABEL_RE.fullmatch(label):
                raise CitationValidationError("证据编号格式非法")
            item = by_label.get(label)
            if item is None:
                raise CitationValidationError("证据编号不属于本次检索证据")
            key = (claim_no, item.chunk_id)
            if key in seen:
                continue
            seen.add(key)
            quote, start, end = _select_quote(item.text, question, claim.text)
            if item.text[start:end] != quote or not quote:
                raise CitationValidationError("引用摘录与原文片段不一致")
            drafts.append(
                CitationDraft(
                    claim_no=claim_no,
                    label=label,
                    chunk_id=item.chunk_id,
                    version_id=item.version_id,
                    document_id=item.document_id,
                    document_title=item.document_title,
                    page_no=item.page_no,
                    quote=quote,
                    quote_start=start,
                    quote_end=end,
                    claim_text=claim.text,
                )
            )
    if not drafts:
        raise CitationValidationError("回答没有任何合法引用")
    return drafts


def invalid_citation() -> Exception:
    return err(*INVALID_CITATION)
