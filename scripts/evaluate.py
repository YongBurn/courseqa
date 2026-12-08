"""离线评测：固定问题集上的检索指标与可选生成运行记录。

只读取本地数据库与私有存储，不修改业务数据。输出目录默认 var/evaluation/<run_id>/，
包含 config.json、raw.jsonl、summary.json。演示问题集为合成标注，不得当作真实课程实验结论。
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from courseqa.config import get_settings
from courseqa.domains.ingestion.embeddings import embedding_config
from courseqa.domains.qa.citations import CitationValidationError, build_citations
from courseqa.domains.qa.providers import GenerationError, get_provider
from courseqa.domains.retrieval.service import RetrievalResult, retrieve
from courseqa.infrastructure.database import create_engine_and_session
from courseqa.infrastructure.orm import Course, Document, DocumentVersion, IndexBuild
from sqlalchemy import select


def _load_dataset(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _matches(item, group: list[dict]) -> bool:
    for expected in group:
        if item.document_title != expected["document_title"]:
            continue
        if expected.get("page_no") is not None and item.page_no != expected["page_no"]:
            continue
        return True
    return False


def _metrics(ranking, groups: list[list[dict]], k: int):
    top = ranking[:k]
    matched_groups = 0
    first_rank = None
    for group_index, group in enumerate(groups):
        found_rank = None
        for rank, item in enumerate(top, start=1):
            if _matches(item, group):
                found_rank = rank
                break
        if found_rank is not None:
            matched_groups += 1
            if first_rank is None:
                first_rank = found_rank
    return {
        "hit": 1.0 if matched_groups else 0.0,
        "recall": matched_groups / len(groups) if groups else 0.0,
        "mrr": 1.0 / first_rank if first_rank else 0.0,
    }


def _ranking(result: RetrievalResult, mode: str):
    if mode == "bm25":
        return [result.all_by_id[chunk_id] for chunk_id in result.bm25_ids if chunk_id in result.all_by_id]
    if mode == "vector":
        return [result.all_by_id[chunk_id] for chunk_id in result.vector_ids if chunk_id in result.all_by_id]
    return result.candidates


async def evaluate(dataset_path: Path, course_name: str, output_root: Path, run_generation: bool) -> Path:
    settings = get_settings()
    dataset = _load_dataset(dataset_path)
    run_id = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    out_dir = output_root / run_id
    out_dir.mkdir(parents=True, exist_ok=False)
    engine, session_factory = create_engine_and_session(settings)
    try:
        async with session_factory() as db:
            course = (
                await db.execute(select(Course).where(Course.name == course_name))
            ).scalar_one_or_none()
            if course is None or course.active_index_id is None:
                raise SystemExit("未找到课程或课程还没有已发布索引")
            index = await db.get(IndexBuild, course.active_index_id)
            assert index is not None
            corpus = []
            for row in (
                await db.execute(
                    select(Document.title, DocumentVersion.id, DocumentVersion.version_no, DocumentVersion.sha256)
                    .join(DocumentVersion, DocumentVersion.document_id == Document.id)
                    .where(Document.course_id == course.id, Document.status == "active")
                )
            ).all():
                corpus.append({"title": row[0], "version_id": str(row[1]), "version_no": row[2], "sha256": row[3]})
            config = {
                "run_id": run_id,
                "created_at": datetime.now(UTC).isoformat(),
                "dataset": {"path": str(dataset_path), "sha256": _sha256(dataset_path), "count": len(dataset)},
                "course": {"id": str(course.id), "name": course.name},
                "index": {"id": str(index.id), "chunk_count": index.chunk_count, "config": index.config},
                "corpus": corpus,
                "retrieval": {
                    "bm25_top_k": settings.bm25_top_k,
                    "vector_top_k": settings.vector_top_k,
                    "rrf_constant": settings.rrf_constant,
                    "final_top_k": settings.final_top_k,
                },
                "embedding": embedding_config(settings),
                "generation": {
                    "backend": settings.generation_backend,
                    "model": settings.generation_model or "fake-extractive-v1",
                    "endpoint_mode": settings.model_endpoint_mode,
                },
                "environment": settings.environment,
                "note": "问题集为合成演示标注；结果为原型验证，不代表真实课程实验结论。",
            }
            (out_dir / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
            provider = get_provider(settings) if run_generation else None
            raw_path = out_dir / "raw.jsonl"
            aggregates: dict[str, list[dict]] = defaultdict(list)
            refusal = {"answerable_refused": 0, "unanswerable_refused": 0, "answerable": 0, "unanswerable": 0, "failed": 0}
            with raw_path.open("w", encoding="utf-8") as handle:
                for question in dataset:
                    result = await retrieve(db, index=index, question=question["question"], settings=settings)
                    record = {
                        "question_id": question["question_id"],
                        "question": question["question"],
                        "question_type": question["question_type"],
                        "answerable": question["answerable"],
                        "split": question.get("split", "test"),
                        "query_tokens": result.query_tokens,
                        "retrieved": [
                            {
                                "rank": rank,
                                "document_title": item.document_title,
                                "page_no": item.page_no,
                                "chunk_id": str(item.chunk_id),
                                "bm25_rank": item.bm25_rank,
                                "vector_rank": item.vector_rank,
                                "rrf_score": round(item.rrf_score, 6),
                            }
                            for rank, item in enumerate(result.candidates, start=1)
                        ],
                    }
                    if question["answerable"]:
                        for mode in ("bm25", "vector", "rrf"):
                            record[f"{mode}@8"] = _metrics(_ranking(result, mode), question["evidence_groups"], 8)
                            aggregates[mode].append(record[f"{mode}@8"])
                        refusal["answerable"] += 1
                    else:
                        refusal["unanswerable"] += 1
                    if provider is not None and question.get("split", "test") == "test":
                        if settings.model_endpoint_mode == "external" and any(
                            not item.external_processing_allowed for item in result.evidence
                        ):
                            record["generation"] = {
                                "state": "blocked",
                                "reason": "EXTERNAL_PROCESSING_DENIED",
                            }
                            refusal["blocked"] = refusal.get("blocked", 0) + 1
                            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                            continue
                        try:
                            generated = await provider.generate(question["question"], result.evidence)
                            state = "answered" if generated.status == "answered" else "refused"
                            citations = []
                            if generated.status == "answered":
                                drafts = build_citations(
                                    answer=generated, evidence=result.evidence, question=question["question"]
                                )
                                citations = [draft.label for draft in drafts]
                            record["generation"] = {
                                "state": state,
                                "claims": [claim.text for claim in generated.claims],
                                "citations": citations,
                                "missing_information": generated.missing_information,
                            }
                            if state == "refused":
                                key = "unanswerable_refused" if not question["answerable"] else "answerable_refused"
                                refusal[key] += 1
                        except (GenerationError, CitationValidationError) as exc:
                            record["generation"] = {"state": "failed", "error": type(exc).__name__}
                            refusal["failed"] += 1
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            summary = {
                "run_id": run_id,
                "dataset_sha256": config["dataset"]["sha256"],
                "count": len(dataset),
                "retrieval": {},
                "generation": refusal if run_generation else "not_run",
                "note": config["note"],
            }
            for mode, values in aggregates.items():
                summary["retrieval"][mode] = {
                    "hit@8": round(sum(v["hit"] for v in values) / len(values), 4),
                    "recall@8": round(sum(v["recall"] for v in values) / len(values), 4),
                    "mrr@8": round(sum(v["mrr"] for v in values) / len(values), 4),
                    "answerable_count": len(values),
                }
            (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            print(f"输出目录：{out_dir}")
            return out_dir
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default=str(ROOT / "docs" / "evaluation" / "questions.demo.jsonl"))
    parser.add_argument("--course", default="数据库原理（合成演示课程）")
    parser.add_argument("--output", default=str(ROOT / "var" / "evaluation"))
    parser.add_argument("--run-generation", action="store_true")
    args = parser.parse_args()
    asyncio.run(evaluate(Path(args.dataset), args.course, Path(args.output), args.run_generation))


if __name__ == "__main__":
    main()
