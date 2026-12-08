"""BM25 关键词检索（中文 jieba 分词，英文保留技术术语）。"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from courseqa.domains.ingestion.text import tokenize


@dataclass(frozen=True)
class Bm25Hit:
    chunk_id: object
    score: float


class Bm25Index:
    def __init__(self, documents: list[tuple[object, str]], *, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self._ids: list[object] = []
        self._freqs: list[Counter[str]] = []
        self._lengths: list[int] = []
        df: Counter[str] = Counter()
        for chunk_id, text in documents:
            tokens = tokenize(text)
            freq = Counter(tokens)
            self._ids.append(chunk_id)
            self._freqs.append(freq)
            self._lengths.append(len(tokens))
            df.update(freq.keys())
        self._n = len(self._ids)
        self._avgdl = (sum(self._lengths) / self._n) if self._n else 0.0
        self._idf: dict[str, float] = {
            term: math.log(1 + (self._n - count + 0.5) / (count + 0.5))
            for term, count in df.items()
        }

    def search(self, query: str, limit: int) -> list[Bm25Hit]:
        query_terms = [term for term in tokenize(query) if term in self._idf]
        if not query_terms or not self._n:
            return []
        hits: list[Bm25Hit] = []
        for index, freq in enumerate(self._freqs):
            length = self._lengths[index] or 1
            score = 0.0
            for term in query_terms:
                tf = freq.get(term, 0)
                if not tf:
                    continue
                idf = self._idf[term]
                score += idf * (tf * (self.k1 + 1)) / (
                    tf + self.k1 * (1 - self.b + self.b * length / (self._avgdl or 1))
                )
            if score > 0:
                hits.append(Bm25Hit(self._ids[index], score))
        hits.sort(key=lambda hit: (-hit.score, str(hit.chunk_id)))
        return hits[:limit]
