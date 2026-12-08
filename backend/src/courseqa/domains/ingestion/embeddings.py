"""嵌入适配层：固定 512 维契约，校验维度与数值，不参与授权判断。

默认 `hash` 后端是确定、可复现的开发替身（词袋哈希），用于离线测试与演示，
不代表 BAAI/bge-small-zh-v1.5 的语义能力；配置为 sentence_transformers 时
才会加载真实模型权重（权重不随项目提交）。
"""

from __future__ import annotations

import hashlib
import math
from functools import lru_cache
from pathlib import Path
from typing import Protocol

import numpy as np

from courseqa.config import Settings
from courseqa.domains.ingestion.text import tokenize
from courseqa.errors import err


class EmbeddingError(Exception):
    pass


class EmbeddingProvider(Protocol):
    model: str
    revision: str
    dimension: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashEmbeddingProvider:
    """基于词项哈希的确定性 512 维向量；用于测试与演示，不宣称语义效果。"""

    def __init__(self, dimension: int) -> None:
        self.dimension = dimension
        self.model = "dev-hash-embedding"
        self.revision = "dev-hash-v2"

    def _one(self, text: str) -> list[float]:
        vector = np.zeros(self.dimension, dtype=np.float64)
        tokens = tokenize(text)
        if not tokens:
            return vector.tolist()
        for token in tokens:
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            value = int.from_bytes(digest, "big")
            index = value % self.dimension
            sign = 1.0 if (value >> 63) & 1 else -1.0
            weight = 1.0 + math.log1p(len(token))
            vector[index] += sign * weight
        norm = float(np.linalg.norm(vector))
        if norm > 0:
            vector /= norm
        return vector.tolist()

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(text) for text in texts]


class FastEmbedProvider:
    """基于 fastembed(ONNX) 的 BGE 本地嵌入；模型权重放在部署目录，不随仓库提交。"""

    def __init__(self, model_name: str, revision: str, dimension: int, model_path: str) -> None:
        from pathlib import Path

        path = Path(model_path)
        if not path.is_dir() or not (path / "model_optimized.onnx").exists():
            raise EmbeddingError(
                f"未找到本地 BGE 模型：{path}；请先准备模型文件或改用 hash 后端"
            )
        try:
            from fastembed import TextEmbedding
        except ImportError as exc:  # pragma: no cover
            raise EmbeddingError(
                "fastembed 未安装；请安装 fastembed 或改用 COURSEQA_EMBEDDING_BACKEND=hash"
            ) from exc
        try:
            self._model = TextEmbedding(
                model_name=model_name, specific_model_path=str(path)
            )
        except Exception as exc:
            raise EmbeddingError("BGE 模型加载失败，请检查模型文件完整性") from exc
        self.model = model_name
        self.revision = revision
        self.dimension = dimension

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = list(self._model.embed(texts))
        return [np.asarray(vector, dtype=np.float64).tolist() for vector in vectors]


class SentenceTransformerProvider:
    def __init__(self, model_name: str, revision: str, dimension: int) -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - 依赖未安装时的明确失败
            raise EmbeddingError(
                "sentence_transformers 未安装；请安装可选依赖或改用 COURSEQA_EMBEDDING_BACKEND=hash"
            ) from exc
        try:
            self._model = SentenceTransformer(model_name, revision=revision)
        except Exception as exc:
            raise EmbeddingError("嵌入模型加载失败，请检查模型名称、revision 与本地权重") from exc
        actual = int(self._model.get_sentence_embedding_dimension() or 0)
        if actual != dimension:
            raise EmbeddingError(f"嵌入维度不一致：配置 {dimension}，模型输出 {actual}")
        self.model = model_name
        self.revision = revision
        self.dimension = dimension

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.encode(
            texts, normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False
        )
        return np.asarray(vectors, dtype=np.float64).tolist()


def build_provider(settings: Settings) -> EmbeddingProvider:
    if settings.embedding_backend == "hash":
        return HashEmbeddingProvider(settings.embedding_dim)
    if settings.embedding_backend == "fastembed":
        path = (
            settings.embedding_model_path
            if Path(settings.embedding_model_path).is_absolute()
            else str(settings.project_root / settings.embedding_model_path)
        )
        return _fastembed_cached(
            settings.embedding_model,
            settings.embedding_revision,
            settings.embedding_dim,
            path,
        )
    return _sentence_transformer_cached(
        settings.embedding_model, settings.embedding_revision, settings.embedding_dim
    )


@lru_cache(maxsize=4)
def _fastembed_cached(
    model_name: str, revision: str, dimension: int, model_path: str
) -> FastEmbedProvider:
    return FastEmbedProvider(model_name, revision, dimension, model_path)


@lru_cache(maxsize=2)
def _sentence_transformer_cached(
    model_name: str, revision: str, dimension: int
) -> SentenceTransformerProvider:
    return SentenceTransformerProvider(model_name, revision, dimension)


def embed_texts(provider: EmbeddingProvider, texts: list[str], dimension: int) -> list[list[float]]:
    vectors = provider.embed(texts)
    if len(vectors) != len(texts):
        raise EmbeddingError("嵌入返回数量与输入不一致")
    checked: list[list[float]] = []
    for vector in vectors:
        if len(vector) != dimension:
            raise EmbeddingError(f"嵌入维度必须是 {dimension}，实际 {len(vector)}")
        array = np.asarray(vector, dtype=np.float64)
        if not np.all(np.isfinite(array)):
            raise EmbeddingError("嵌入包含非有限数值")
        checked.append(array.tolist())
    return checked


def embedding_config(settings: Settings) -> dict[str, str | int]:
    """记录到索引快照与问答 run_config 的嵌入契约。"""
    return {
        "backend": settings.embedding_backend,
        "model": settings.embedding_model
        if settings.embedding_backend != "hash"
        else "dev-hash-embedding",
        "revision": settings.embedding_revision
        if settings.embedding_backend != "hash"
        else "dev-hash-v2",
        "dimension": settings.embedding_dim,
    }


def assert_same_embedding(settings: Settings, model: str, revision: str, dimension: int) -> None:
    expected = embedding_config(settings)
    if (model, revision, dimension) != (
        expected["model"],
        expected["revision"],
        expected["dimension"],
    ):
        raise err(
            "EMBEDDING_MISMATCH",
            "索引使用了不同的嵌入模型版本，请使用当前配置重建索引。",
            409,
        )
