"""面向界面的能力标签，明确区分开发替身与真实模型。"""

from __future__ import annotations

from courseqa.config import Settings


def generation_label(settings: Settings) -> str:
    if settings.generation_backend == "fake":
        return "开发替身模型（抽取式基线，非大语言模型）"
    return f"外部生成模型端点（{settings.generation_model or '未命名模型'}）"


def embedding_label(settings: Settings) -> str:
    if settings.embedding_backend == "hash":
        return "开发替身嵌入（词项哈希，512 维，非语义模型）"
    return f"{settings.embedding_model}@{settings.embedding_revision}"
