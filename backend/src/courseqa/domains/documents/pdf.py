"""PDF 上传校验与物理页文本提取。

只接受文本型 PDF：校验扩展名、声明类型、文件签名、大小、页数与解析器可读性。
加密、损坏或没有可提取文字的 PDF 在异步导入阶段给出稳定错误码，不做 OCR。
"""

from __future__ import annotations

import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from courseqa.errors import (
    INVALID_PDF,
    NO_EXTRACTABLE_TEXT,
    TOO_MANY_PAGES,
    UNSUPPORTED_PDF,
    UPLOAD_TOO_LARGE,
    err,
)

PDF_MAGIC = b"%PDF-"
PDF_CONTENT_TYPES = {"application/pdf", "application/x-pdf", "application/octet-stream"}
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass(frozen=True)
class PdfInfo:
    sha256: str
    byte_size: int
    page_count: int


@dataclass(frozen=True)
class PageText:
    page_no: int
    text: str
    normalized_text: str
    char_count: int
    is_empty: bool
    warning: str | None = None
    ocr: bool = False


def normalize_text(raw: str) -> str:
    """规范化用于检索与引用的文本：统一换行、全半角与空白，保留段落结构。"""
    text = unicodedata.normalize("NFKC", raw.replace("\r\n", "\n").replace("\r", "\n"))
    text = _CONTROL_RE.sub("", text)
    lines = [re.sub(r"[ \t\u3000]+", " ", line).strip() for line in text.split("\n")]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def validate_upload(
    *, filename: str | None, content_type: str | None, data: bytes, max_bytes: int, max_pages: int
) -> PdfInfo:
    if not filename or not filename.lower().endswith(".pdf"):
        raise err(*UNSUPPORTED_PDF)
    if content_type and content_type.split(";")[0].strip().lower() not in PDF_CONTENT_TYPES:
        raise err(*UNSUPPORTED_PDF)
    if len(data) > max_bytes:
        raise err(*UPLOAD_TOO_LARGE)
    if len(data) < 8 or not data.startswith(PDF_MAGIC):
        raise err(*INVALID_PDF)
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise err(*UNSUPPORTED_PDF)
        page_count = len(reader.pages)
    except (PdfReadError, ValueError, OSError):
        raise err(*INVALID_PDF)
    if page_count < 1:
        raise err(*INVALID_PDF)
    if page_count > max_pages:
        raise err(*TOO_MANY_PAGES)
    return PdfInfo(sha256=hashlib.sha256(data).hexdigest(), byte_size=len(data), page_count=page_count)


def extract_pages(
    data: bytes, *, ocr_engine=None, ocr_scale: float = 2.0
) -> list[PageText]:
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
    except (PdfReadError, ValueError, OSError):
        raise err(*INVALID_PDF)
    if reader.is_encrypted:
        raise err(*UNSUPPORTED_PDF)
    pages: list[PageText] = []
    for index, page in enumerate(reader.pages, start=1):
        warning: str | None = None
        ocr_used = False
        try:
            raw = page.extract_text() or ""
        except Exception:  # noqa: BLE001 - 单个物理页失败不阻断其他页，但记录警告
            raw = ""
            warning = "该页文本提取失败"
        normalized = normalize_text(raw)
        if len(normalized) < 5 and ocr_engine is not None:
            try:
                from courseqa.domains.documents.ocr import render_page

                image = render_page(data, index - 1, ocr_scale)
                recognized = ocr_engine.recognize(image)
                if recognized.text.strip():
                    raw = recognized.text
                    normalized = normalize_text(raw)
                    warning = f"OCR 识别（平均置信度 {recognized.confidence:.2f}）"
                    ocr_used = True
                else:
                    warning = "OCR 未识别出文字"
            except Exception:  # noqa: BLE001 - OCR 单页失败不阻断其他页
                warning = "OCR 识别失败"
        char_count = len(normalized)
        is_empty = char_count < 5
        if is_empty and warning is None:
            warning = "该页没有可提取文字"
        pages.append(
            PageText(
                page_no=index,
                text=raw,
                normalized_text=normalized,
                char_count=char_count,
                is_empty=is_empty,
                warning=warning,
                ocr=ocr_used,
            )
        )
    if not any(not page.is_empty for page in pages):
        raise err(*NO_EXTRACTABLE_TEXT)
    return pages
