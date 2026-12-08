"""FR11/FR12：结构化答案与引用合法性校验。"""

from __future__ import annotations

import uuid

import pytest

from courseqa.domains.qa.citations import CitationValidationError, build_citations
from courseqa.domains.qa.providers import Claim, GeneratedAnswer
from courseqa.domains.retrieval.service import Evidence


def _evidence(text: str = "第三范式要求非主属性不传递依赖于候选键。BCNF 要求决定因素是超键。") -> Evidence:
    return Evidence(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        version_id=uuid.uuid4(),
        document_title="数据库原理",
        version_no=1,
        page_no=3,
        heading_path="第3章 > 3.3 范式",
        text=text,
        content_hash="x" * 64,
        token_count=20,
    )


def test_valid_citation_quotes_real_substring():
    evidence = _evidence()
    answer = GeneratedAnswer(
        status="answered",
        claims=[Claim(text="第三范式消除传递依赖", evidence_ids=["E1"])],
    )
    drafts = build_citations(answer=answer, evidence=[evidence], question="第三范式是什么")
    assert len(drafts) == 1
    draft = drafts[0]
    assert draft.quote == evidence.text[draft.quote_start : draft.quote_end]
    assert draft.page_no == 3
    assert draft.label == "E1"


def test_unknown_evidence_label_is_rejected():
    answer = GeneratedAnswer(
        status="answered", claims=[Claim(text="结论", evidence_ids=["E9"])]
    )
    with pytest.raises(CitationValidationError):
        build_citations(answer=answer, evidence=[_evidence()], question="q")


def test_claim_without_evidence_is_rejected():
    answer = GeneratedAnswer(status="answered", claims=[Claim(text="无依据结论", evidence_ids=[])])
    with pytest.raises(CitationValidationError):
        build_citations(answer=answer, evidence=[_evidence()], question="q")


def test_refusal_with_claims_is_rejected():
    answer = GeneratedAnswer(
        status="insufficient_evidence",
        claims=[Claim(text="不应出现的断言", evidence_ids=["E1"])],
    )
    with pytest.raises(CitationValidationError):
        build_citations(answer=answer, evidence=[_evidence()], question="q")


def test_refusal_without_claims_is_valid():
    answer = GeneratedAnswer(status="insufficient_evidence", claims=[])
    assert build_citations(answer=answer, evidence=[], question="q") == []


def test_multiple_claims_can_share_evidence_without_duplicate_rows():
    evidence = _evidence()
    answer = GeneratedAnswer(
        status="answered",
        claims=[
            Claim(text="第三范式", evidence_ids=["E1"]),
            Claim(text="候选键", evidence_ids=["E1"]),
        ],
    )
    drafts = build_citations(answer=answer, evidence=[evidence], question="q")
    assert len(drafts) == 2
    assert [draft.claim_no for draft in drafts] == [1, 2]
