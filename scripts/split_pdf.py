"""按页拆分 PDF，便于满足单文件 30 MiB / 300 页导入限制。

用法：
    python scripts/split_pdf.py --input book.pdf --pages-per-part 140
    python scripts/split_pdf.py --input book.pdf --parts 3

拆分只复制页面，不重新压缩图片；若单份仍超过 30 MiB，需要先压缩/降采样扫描图。
拆分后每份的物理页从 1 开始，引用页码是“该分册页码”，原书页码会写在文件名中。
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

from pypdf import PdfReader, PdfWriter

MAX_BYTES = 30 * 1024 * 1024


def split(input_path: Path, output_dir: Path, pages_per_part: int | None, parts: int | None) -> list[Path]:
    reader = PdfReader(str(input_path))
    total = len(reader.pages)
    if total == 0:
        raise SystemExit("PDF 没有页面")
    if pages_per_part is None:
        parts = parts or math.ceil(total / 300)
        pages_per_part = math.ceil(total / parts)
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []
    for start in range(0, total, pages_per_part):
        end = min(total, start + pages_per_part)
        writer = PdfWriter()
        for index in range(start, end):
            writer.add_page(reader.pages[index])
        target = output_dir / f"{input_path.stem}-pages-{start + 1:04d}-{end:04d}.pdf"
        with target.open("wb") as handle:
            writer.write(handle)
        size = target.stat().st_size
        outputs.append(target)
        flag = "OK" if size <= MAX_BYTES else "TOO LARGE，请先压缩图片"
        print(f"{target.name}: {end - start} 页, {size / 1024 / 1024:.1f} MiB [{flag}]")
    return outputs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", default="var/pdf-parts")
    parser.add_argument("--pages-per-part", type=int, default=None)
    parser.add_argument("--parts", type=int, default=None)
    args = parser.parse_args()
    outputs = split(Path(args.input), Path(args.output_dir), args.pages_per_part, args.parts)
    if any(path.stat().st_size > MAX_BYTES for path in outputs):
        sys.exit(2)


if __name__ == "__main__":
    main()
