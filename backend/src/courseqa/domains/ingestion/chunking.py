"""页内分块：固定分块与结构分块。

- 任何片段不得跨物理页；短页保留。
- 每块记录页内序号、章节路径、token 估算与内容摘要。
- 结构分块先识别标题/自然段，再在页内按预算合并；超长段落回退到句子边界切分。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from courseqa.domains.ingestion.text import count_tokens, join_units, split_sentences

_HEADING_PATTERNS = [
    re.compile(r"^第[一二三四五六七八九十百零〇0-9]+[章节讲部分篇]"),
    re.compile(r"^\d+(?:\.\d+){0,3}[\s、.．]"),
    re.compile(r"^[一二三四五六七八九十]+[、.．]"),
    re.compile(r"^(Chapter|CHAPTER|Section|SECTION)\b"),
    re.compile(r"^(附录|参考文献|实验|小结|习题|本章小结)"),
]


@dataclass(frozen=True)
class ChunkDraft:
    ordinal: int
    text: str
    heading_path: str
    token_count: int
    content_hash: str


def _is_heading(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 40:
        return False
    if stripped[-1] in "。！？!?；;，,、":
        return False
    if any(pattern.match(stripped) for pattern in _HEADING_PATTERNS):
        return True
    # 短且无句末标点的独立行，通常是小标题；仅在整行不超过 18 字时采用。
    return len(stripped) <= 18 and not re.search(r"[。！？!?；;：:]", stripped)


def _heading_level(line: str) -> int:
    stripped = line.strip()
    match = re.match(r"^(\d+(?:\.\d+)*)", stripped)
    if match:
        return match.group(1).count(".") + 1
    if re.match(r"^第[一二三四五六七八九十百零〇0-9]+章", stripped):
        return 1
    if re.match(r"^第[一二三四五六七八九十百零〇0-9]+节", stripped):
        return 2
    return 3


def _pack_units(units: list[str], target: int, overlap: int) -> list[str]:
    """按 token 预算把句子装成块，块间按句子重叠。"""
    chunks: list[str] = []
    index = 0
    while index < len(units):
        current: list[str] = []
        tokens = 0
        cursor = index
        while cursor < len(units):
            unit_tokens = max(1, count_tokens(units[cursor]))
            if current and tokens + unit_tokens > target:
                break
            current.append(units[cursor])
            tokens += unit_tokens
            cursor += 1
        if not current:
            current = [units[index]]
            cursor = index + 1
        chunks.append(join_units(current))
        if cursor >= len(units):
            break
        # 回退若干句作为下一块的重叠上下文，保证前进。
        back = 0
        overlap_tokens = 0
        while cursor - back - 1 > index and overlap_tokens < overlap:
            back += 1
            overlap_tokens += max(1, count_tokens(units[cursor - back]))
        index = max(index + 1, cursor - back)
    return chunks


def _structural_groups(text: str) -> list[tuple[str, list[str]]]:
    groups: list[tuple[str, list[str]]] = []
    heading_stack: list[tuple[int, str]] = []
    paragraphs: list[str] = []

    def flush() -> None:
        if paragraphs:
            path = " > ".join(item[1] for item in heading_stack)
            groups.append((path[:512], list(paragraphs)))
            paragraphs.clear()

    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        if _is_heading(stripped):
            flush()
            level = _heading_level(stripped)
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, stripped))
            paragraphs.append(stripped)
            continue
        paragraphs.append(stripped)
    flush()
    return groups


def chunk_page(
    normalized_text: str, *, mode: str, target_tokens: int, overlap_tokens: int
) -> list[ChunkDraft]:
    text = normalized_text.strip()
    if not text:
        return []
    drafts: list[ChunkDraft] = []
    if mode == "structural":
        for heading_path, paragraphs in _structural_groups(text):
            units: list[str] = []
            for paragraph in paragraphs:
                units.extend(split_sentences(paragraph))
            for piece in _pack_units(units, target_tokens, overlap_tokens):
                drafts.append(_make_draft(piece, heading_path, len(drafts) + 1))
    else:
        units = split_sentences(text)
        for piece in _pack_units(units, target_tokens, overlap_tokens):
            drafts.append(_make_draft(piece, "", len(drafts) + 1))
    return [draft for draft in drafts if draft.text]


def _make_draft(text: str, heading_path: str, ordinal: int) -> ChunkDraft:
    return ChunkDraft(
        ordinal=ordinal,
        text=text,
        heading_path=heading_path,
        token_count=count_tokens(text),
        content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )
