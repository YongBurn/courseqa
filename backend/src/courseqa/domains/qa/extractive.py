"""原文优先：让模型只做“选句子”，系统校验句子确实是证据原文。

模型不生成解释，只返回 evidence_id + quote；校验失败就回退到正常生成。
"""

from __future__ import annotations

from typing import Any

from courseqa.domains.qa.providers import Claim, GeneratedAnswer, Provider

_EXPLAIN_MARKERS = (
    "解释",
    "没看懂",
    "不理解",
    "简单",
    "通俗",
    "大白话",
    "举例",
    "说明一下",
    "什么意思",
    "总结",
    "概括",
    "分析",
)


_ORIGINAL_MARKERS = ("原文", "书上", "教材原话", "逐字", "引用原文", "按书")


def is_original_request(question: str) -> bool:
    """只有用户明确要原文时才走摘录；默认由模型基于证据生成。"""
    return any(marker in question for marker in _ORIGINAL_MARKERS)


def is_explanation_request(question: str) -> bool:
    """用户明确要求解释/通俗说明时，不要再返回原文摘录。"""
    return any(marker in question for marker in _EXPLAIN_MARKERS)


def _expand_quote(text: str, quote: str, max_chars: int = 600) -> str:
    """把选中的句子扩到所在段落/相邻句，避免定义题只返回半句话。"""
    position = text.find(quote)
    if position < 0:
        return quote
    # 先尝试整段；OCR 文本常有逐行换行，段落可能只有一行，因此再用句子窗口兜底。
    start = text.rfind("\n", 0, position) + 1
    end = text.find("\n", position + len(quote))
    paragraph = text[start : end if end >= 0 else len(text)].strip()
    if len(quote) <= len(paragraph) <= max_chars:
        return paragraph
    # 向前后各扩一句，边界按中文句末/换行。
    left = position
    for _ in range(2):
        cut = max(
            text.rfind("。", 0, left),
            text.rfind("！", 0, left),
            text.rfind("？", 0, left),
            text.rfind("\n", 0, left),
        )
        if cut <= 0:
            left = 0
            break
        left = cut + 1
    right = position + len(quote)
    for _ in range(2):
        cuts = [
            index
            for index in (
                text.find("。", right),
                text.find("！", right),
                text.find("？", right),
                text.find("\n", right),
            )
            if index >= 0
        ]
        if not cuts:
            right = len(text)
            break
        right = min(cuts) + 1
    expanded = text[left:right].strip()
    if len(expanded) <= max_chars:
        return expanded
    window = expanded[:max_chars]
    cut = max(window.rfind("。"), window.rfind("！"), window.rfind("？"))
    return window[: cut + 1] if cut >= max_chars // 2 else window


async def select_extractive_answer(
    provider: Provider,
    *,
    question: str,
    evidence: list[Any],
    max_spans: int,
) -> tuple[GeneratedAnswer | None, str]:
    selector = getattr(provider, "select_quotes", None)
    if selector is None:
        return None, "selector_unsupported"
    try:
        raw = await selector(question, evidence, max_spans)
    except Exception:  # noqa: BLE001 - 定位失败不应阻断问答，回退生成
        return None, "selector_error"
    if not isinstance(raw, dict) or raw.get("answerable") is not True:
        return None, "selector_not_answerable"
    labels = {f"E{position}": item for position, item in enumerate(evidence, start=1)}
    quotes: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for span in raw.get("spans", []):
        if not isinstance(span, dict):
            continue
        label = str(span.get("evidence_id", "")).strip()
        quote = str(span.get("quote", "")).strip()
        item = labels.get(label)
        if item is None or not quote or len(quote) > 600:
            continue
        if quote not in item.text:
            continue
        quote = _expand_quote(item.text, quote)
        if quote not in item.text:
            continue
        key = (label, quote)
        if key in seen:
            continue
        seen.add(key)
        quotes.append(key)
        if len(quotes) >= max_spans:
            break
    if not quotes:
        return None, "invalid_quote"
    return (
        GeneratedAnswer(
            status="answered",
            claims=[Claim(text=quote, evidence_ids=[label]) for label, quote in quotes],
        ),
        "extracted",
    )
