"""可选 OCR：渲染扫描页并识别中文文本。"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

pytest.importorskip("pypdfium2")
pytest.importorskip("rapidocr_onnxruntime")
pytest.importorskip("PIL")

from courseqa.domains.documents.ocr import RapidOcrEngine
from courseqa.domains.documents.pdf import extract_pages

FONT = Path(r"C:\Windows\Fonts\simhei.ttf")


def _scanned_pdf_bytes() -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (1200, 800), "white")
    draw = ImageDraw.Draw(image)
    if not FONT.exists():
        pytest.skip("缺少中文字体，无法生成扫描测试页")
    font = ImageFont.truetype(str(FONT), 64)
    draw.text((80, 120), "数据库系统概论", fill="black", font=font)
    draw.text((80, 260), "第三范式", fill="black", font=font)
    draw.text((80, 400), "关系数据库", fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PDF")
    return buffer.getvalue()


def test_ocr_recognizes_scanned_chinese_page():
    data = _scanned_pdf_bytes()
    engine = RapidOcrEngine(min_confidence=0.3)
    pages = extract_pages(data, ocr_engine=engine, ocr_scale=2.0)
    assert len(pages) == 1
    assert not pages[0].is_empty
    assert "数据" in pages[0].normalized_text
    assert "第三范式" in pages[0].normalized_text
    assert "OCR" in (pages[0].warning or "")
