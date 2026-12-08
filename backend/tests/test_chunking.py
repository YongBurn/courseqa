"""FR04/FR05：文本规范化、分块边界、章节目录与 token 预算。"""

from __future__ import annotations

from courseqa.domains.documents.pdf import normalize_text
from courseqa.domains.ingestion.chunking import chunk_page
from courseqa.domains.ingestion.text import count_tokens, split_sentences, tokenize

PAGE = (
    "第3章 关系数据库\n\n"
    "3.1 关系模型\n"
    "关系模型用二维表表示实体。主键唯一标识元组，外键引用另一关系的主键。\n\n"
    "3.2 范式\n"
    "第一范式要求属性原子。第二范式消除部分依赖。第三范式消除传递依赖。BCNF 要求每个决定因素是超键。"
)


def test_normalize_text_handles_fullwidth_and_whitespace():
    raw = "ＡＢＣ　　数据库\r\n\r\n\r\n  主键  "
    normalized = normalize_text(raw)
    assert "ABC" in normalized
    assert "\r" not in normalized
    assert "\n\n\n" not in normalized
    assert normalized.endswith("主键")


def test_tokenizer_keeps_english_terms_and_chinese_words():
    tokens = tokenize("BCNF 与 SQL 中的主键和外键")
    assert "bcnf" in tokens
    assert "sql" in tokens
    assert "主键" in tokens
    assert "外键" in tokens


def test_chunks_never_cross_page_and_ordinals_are_sequential():
    chunks = chunk_page(normalize_text(PAGE), mode="fixed", target_tokens=40, overlap_tokens=8)
    assert chunks
    assert [chunk.ordinal for chunk in chunks] == list(range(1, len(chunks) + 1))
    flat_page = normalize_text(PAGE).replace("\n", "")
    for chunk in chunks:
        assert chunk.text.replace(" ", "") in flat_page.replace(" ", "")
        assert chunk.token_count <= 80


def test_structural_chunk_keeps_heading_path():
    chunks = chunk_page(PAGE, mode="structural", target_tokens=200, overlap_tokens=16)
    assert chunks
    paths = " ".join(chunk.heading_path for chunk in chunks)
    assert "第3章" in paths
    assert "3.1" in paths or "3.2" in paths


def test_long_paragraph_splits_with_overlap():
    text = "。".join(f"这是第{i}条关于数据库事务与并发的说明" for i in range(30)) + "。"
    chunks = chunk_page(text, mode="fixed", target_tokens=60, overlap_tokens=12)
    assert len(chunks) > 2
    for chunk in chunks:
        assert count_tokens(chunk.text) <= 70
    # 相邻块存在重叠句子，避免上下文被切断。
    tail = split_sentences(chunks[0].text)
    assert tail and tail[-1] in chunks[1].text


def test_empty_page_has_no_chunks():
    assert chunk_page("", mode="structural", target_tokens=100, overlap_tokens=10) == []
    assert chunk_page("   \n\n ", mode="fixed", target_tokens=100, overlap_tokens=10) == []
