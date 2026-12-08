"""轻量证据冲突检测。

只识别高相似、极性相反（有/没有、支持/不支持）的句子；
不把“C2 与 B1 不同”这类正常差异误判为冲突。
"""

from __future__ import annotations

from itertools import combinations

from courseqa.domains.ingestion.text import split_sentences, tokenize
from courseqa.domains.retrieval.service import Evidence

_NEGATIONS = (
    "不支持",
    "不允许",
    "不包括",
    "不能",
    "不得",
    "没有",
    "并非",
    "无需",
    "禁止",
    "不是",
    "不",
)


def _negated(text: str) -> bool:
    return any(marker in text for marker in _NEGATIONS)


def detect_evidence_conflicts(evidence: list[Evidence], limit: int = 3) -> list[dict]:
    sentences: list[tuple[str, int, str]] = []
    for position, item in enumerate(evidence, start=1):
        for sentence in split_sentences(item.text):
            clean = sentence.strip()
            if len(clean) >= 12:
                sentences.append((f"E{position}", item.page_no, clean))
    conflicts: list[dict] = []
    for (label_a, page_a, text_a), (label_b, page_b, text_b) in combinations(sentences, 2):
        if _negated(text_a) == _negated(text_b):
            continue
        tokens_a = set(tokenize(text_a))
        tokens_b = set(tokenize(text_b))
        if not tokens_a or not tokens_b:
            continue
        similarity = len(tokens_a & tokens_b) / len(tokens_a | tokens_b)
        if similarity < 0.62:
            continue
        conflicts.append(
            {
                "left": {"label": label_a, "page_no": page_a, "quote": text_a[:300]},
                "right": {"label": label_b, "page_no": page_b, "quote": text_b[:300]},
                "similarity": round(similarity, 4),
            }
        )
        if len(conflicts) >= limit:
            return conflicts
    return conflicts
