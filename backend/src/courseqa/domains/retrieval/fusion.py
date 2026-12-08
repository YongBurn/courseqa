"""倒数排名融合（RRF）与证据去重/预算。"""

from __future__ import annotations

from collections import defaultdict


def rrf_fuse(
    ranked_lists: list[list[object]], *, constant: int = 60
) -> list[tuple[object, float]]:
    """对多路排名取 1/(k+rank) 贡献并求和；rank 从 1 开始，分数不是概率。"""
    scores: dict[object, float] = defaultdict(float)
    for ranking in ranked_lists:
        for rank, item in enumerate(ranking, start=1):
            scores[item] += 1.0 / (constant + rank)
    return sorted(scores.items(), key=lambda pair: (-pair[1], str(pair[0])))


def fuse_detailed(
    ranked_lists: list[list[object]], *, constant: int = 60
) -> list[tuple[object, float, list[int | None]]]:
    """返回融合分数与各路的 1 基排名（未出现为 None），用于实验记录。"""
    scores: dict[object, float] = defaultdict(float)
    positions: dict[object, list[int | None]] = defaultdict(lambda: [None] * len(ranked_lists))
    for lane, ranking in enumerate(ranked_lists):
        for rank, item in enumerate(ranking, start=1):
            scores[item] += 1.0 / (constant + rank)
            positions[item][lane] = rank
    ordered = sorted(scores.items(), key=lambda pair: (-pair[1], str(pair[0])))
    return [(item, score, positions[item]) for item, score in ordered]
