"""中英文混合分词与句子切分（jieba + 术语保留）。

英文统一小写但保留 BCNF、SQL、主键等术语；中文按 jieba 分词。
分词结果用于 BM25、嵌入哈希与分块 token 估算，三者使用同一实现。
"""

from __future__ import annotations

import re
from functools import lru_cache

import jieba

_ASCII_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_+#.\-]*")
_HAN_RE = re.compile(r"[\u4e00-\u9fff]+")

STOPWORDS = {
    "的", "了", "和", "与", "及", "或", "是", "在", "有", "为", "对", "中", "上",
    "下", "个", "这", "那", "之", "也", "都", "而", "被", "把", "从", "到", "就",
    "可以", "一个", "一种", "什么", "如何", "怎么", "哪些", "以及", "进行", "使用",
    "the", "a", "an", "of", "to", "and", "or", "is", "are", "in", "on", "for",
    "with", "by", "as", "at", "be", "this", "that", "it", "what", "how",
}


@lru_cache(maxsize=4096)
def tokenize(text: str) -> tuple[str, ...]:
    tokens: list[str] = []
    for match in re.finditer(r"[\u4e00-\u9fff]+|[A-Za-z0-9][A-Za-z0-9_+#.\-]*", text):
        chunk = match.group(0)
        if _HAN_RE.fullmatch(chunk):
            for word in jieba.lcut(chunk):
                word = word.strip()
                # 单字中文多为虚词或构词碎片，保留会显著降低 BM25 精度。
                if len(word) >= 2 and word not in STOPWORDS:
                    tokens.append(word)
        else:
            word = chunk.casefold().strip(".-")
            if len(word) >= 1 and word not in STOPWORDS:
                tokens.append(word)
    return tuple(tokens)


def count_tokens(text: str) -> int:
    return len(tokenize(text))


_SENTENCE_RE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]?|\n")


def split_sentences(text: str) -> list[str]:
    units: list[str] = []
    for match in _SENTENCE_RE.finditer(text):
        unit = match.group(0).strip()
        if unit:
            units.append(unit)
    return units


def join_units(units: list[str]) -> str:
    out = ""
    for unit in units:
        if out and _needs_space(out[-1], unit[0]):
            out += " "
        out += unit
    return out.strip()


def _needs_space(left: str, right: str) -> bool:
    return left.isascii() and left.isalnum() and right.isascii() and right.isalnum()
