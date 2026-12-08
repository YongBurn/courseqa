"""单轮对话上下文压缩。

不使用“最近 N 条消息”，而是只取上一条成功回答及其对应问题，
抽成主题 + 要点，避免长回答把查询改写淹没。
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from courseqa.domains.ingestion.text import split_sentences, tokenize
from courseqa.infrastructure.orm import MessageRole, MessageState, QaMessage


def _key_points(answer: str, current_question: str, limit: int) -> list[str]:
    blocks = [block.strip() for block in answer.split("\n\n") if block.strip()]
    sentences: list[str] = []
    for block in blocks:
        sentences.extend(split_sentences(block))
    if not sentences:
        return []
    current = set(tokenize(current_question))
    scored: list[tuple[float, int, str]] = []
    for index, sentence in enumerate(sentences):
        tokens = set(tokenize(sentence))
        overlap = len(tokens & current)
        # 定义/条件/结论句通常对追问更有用；同分时保留靠前的句子。
        bonus = 0.2 if any(
            marker in sentence for marker in ("是指", "定义", "要求", "包括", "区别", "因此")
        ) else 0.0
        scored.append((overlap + bonus, -index, sentence.strip()))
    scored.sort(reverse=True)
    return [sentence for _, _, sentence in scored[:limit]]


async def build_turn_context(
    db: AsyncSession,
    *,
    session_id: uuid.UUID,
    current_question: str,
    exclude_message_id: uuid.UUID,
    max_points: int,
    max_chars: int,
) -> str:
    previous = (
        await db.execute(
            select(QaMessage)
            .where(
                QaMessage.session_id == session_id,
                QaMessage.id != exclude_message_id,
                QaMessage.role == MessageRole.assistant,
                QaMessage.state == MessageState.answered,
            )
            .order_by(QaMessage.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if previous is None:
        return ""
    previous_question = (
        await db.get(QaMessage, previous.reply_to_id) if previous.reply_to_id else None
    )
    question_text = (previous_question.content if previous_question else "").strip()
    queries: list[str] = []
    if isinstance(previous.run_config, dict):
        raw = previous.run_config.get("retrieval", {}).get("queries", [])
        if isinstance(raw, list):
            queries = [str(item) for item in raw if str(item).strip()]
    topic = (queries[0] if queries else question_text)[:160]
    points = _key_points(previous.content, current_question, max_points)
    if not points:
        return ""
    lines = [
        f"上一轮问题：{question_text[:300]}",
        f"上一轮检索主题：{topic}",
        "上一轮回答要点：",
        *[f"- {point[:240]}" for point in points],
    ]
    return "\n".join(lines)[:max_chars]
