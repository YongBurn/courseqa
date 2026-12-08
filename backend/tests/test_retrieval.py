"""FR08/FR09/FR10：BM25、向量相似度与 RRF 融合/去重。"""

from __future__ import annotations

import uuid

import pytest

from courseqa.domains.ingestion.embeddings import HashEmbeddingProvider
from courseqa.domains.retrieval.bm25 import Bm25Index
from courseqa.domains.retrieval.fusion import fuse_detailed, rrf_fuse


def test_bm25_ranks_chinese_concept_first():
    docs = [
        (uuid.uuid4(), "第三范式要求非主属性不传递依赖于候选键。"),
        (uuid.uuid4(), "事务的隔离级别包括读已提交与可重复读。"),
        (uuid.uuid4(), "B+ 树索引适合范围查询。"),
    ]
    index = Bm25Index(docs)
    hits = index.search("什么是第三范式", 3)
    assert hits
    assert hits[0].chunk_id == docs[0][0]


def test_bm25_keeps_english_technical_terms():
    docs = [
        (uuid.uuid4(), "BCNF 要求每个非平凡函数依赖的决定因素是超键。"),
        (uuid.uuid4(), "SQL 的 SELECT 语句用于查询。"),
    ]
    index = Bm25Index(docs)
    hits = index.search("BCNF 超键", 2)
    assert hits[0].chunk_id == docs[0][0]


def test_hash_embedding_is_deterministic_and_normalized():
    provider = HashEmbeddingProvider(512)
    first = provider.embed(["主键与外键"])[0]
    second = provider.embed(["主键与外键"])[0]
    assert first == second
    assert len(first) == 512
    assert abs(sum(value * value for value in first) - 1.0) < 1e-6


def test_rrf_fuses_rankings_with_stable_ties():
    a, b, _c = "a", "b", "c"
    fused = rrf_fuse([[a, b], [b, a]], constant=60)
    assert [item for item, _ in fused] == [a, b]
    assert abs(fused[0][1] - (1 / 61 + 1 / 62)) < 1e-12
    tie = fuse_detailed([[a], [b]], constant=60)
    assert {item for item, _, _ in tie} == {a, b}
    assert tie[0][2][0] in (1, None)


def test_rrf_constant_changes_magnitude_not_rank():
    ranking = rrf_fuse([["x", "y"]], constant=10)
    assert ranking[0][0] == "x"
    assert ranking[0][1] > ranking[1][1]


@pytest.mark.parametrize("constant", [1, 60, 120])
def test_rrf_scores_are_not_probabilities(constant):
    fused = rrf_fuse([["a"], ["a"]], constant=constant)
    assert fused[0][1] == 2 / (constant + 1)
    assert fused[0][1] <= 2
