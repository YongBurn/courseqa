"""可选 OCR：仅对没有文本层的物理页做识别。

OCR 是 P0 之外的可选能力：默认关闭，避免把扫描件误当作可检索资料。
启用后仍需满足 30 MiB / 300 页限制；识别质量与语言包由部署环境决定。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from courseqa.config import Settings


class OcrError(Exception):
    pass


@dataclass(frozen=True)
class OcrPageText:
    text: str
    confidence: float
    line_count: int


class RapidOcrEngine:
    """基于 rapidocr_onnxruntime 的本地 CPU OCR，支持中英文混合。"""

    name = "rapidocr"

    def __init__(self, min_confidence: float = 0.5) -> None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:  # pragma: no cover - 依赖缺失时的明确失败
            raise OcrError(
                "未安装 rapidocr_onnxruntime；请安装可选的 OCR 依赖或关闭 COURSEQA_OCR_BACKEND"
            ) from exc
        self._engine = RapidOCR()
        self.min_confidence = min_confidence

    def recognize(self, image: np.ndarray) -> OcrPageText:
        result, _ = self._engine(image)
        if not result:
            return OcrPageText(text="", confidence=0.0, line_count=0)
        lines = []
        scores = []
        for box, text, score in result:
            if float(score) < self.min_confidence or not text.strip():
                continue
            # 以文本框左上角排序，尽量恢复阅读顺序；复杂双栏仍可能交错。
            y = min(point[1] for point in box)
            x = min(point[0] for point in box)
            lines.append((y, x, text.strip()))
            scores.append(float(score))
        lines.sort(key=lambda item: (round(item[0] / 12), item[1]))
        text = "\n".join(item[2] for item in lines)
        confidence = sum(scores) / len(scores) if scores else 0.0
        return OcrPageText(text=text, confidence=confidence, line_count=len(lines))


def build_ocr_engine(settings: Settings) -> RapidOcrEngine | None:
    if settings.ocr_backend == "none":
        return None
    if settings.ocr_backend == "rapidocr":
        return RapidOcrEngine(min_confidence=settings.ocr_min_confidence)
    raise OcrError(f"未知的 OCR 后端：{settings.ocr_backend}")


def render_page(pdf_bytes: bytes, page_index: int, scale: float = 2.0) -> np.ndarray:
    """把 PDF 物理页渲染为 RGB numpy 数组；page_index 从 0 开始。"""
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:  # pragma: no cover
        raise OcrError("未安装 pypdfium2，无法渲染扫描页") from exc
    document = pdfium.PdfDocument(pdf_bytes)
    try:
        page = document[page_index]
        bitmap = page.render(scale=scale)
        return np.asarray(bitmap.to_numpy(), dtype=np.uint8)
    finally:
        document.close()
