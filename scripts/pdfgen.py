"""极简中文 PDF 生成器（仅用于合成演示语料）。

直接嵌入系统 TrueType 字体并写入 ToUnicode CMap，使 pypdf 能按物理页提取
可核验的中文文本。不依赖 reportlab / LibreOffice，也不把字体文件提交到仓库。
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

FONT_CANDIDATES = [
    Path(r"C:\Windows\Fonts\simhei.ttf"),
    Path(r"C:\Windows\Fonts\Deng.ttf"),
    Path(r"C:\Windows\Fonts\simkai.ttf"),
]

PAGE_WIDTH = 595
PAGE_HEIGHT = 842
MARGIN_X = 56
MARGIN_TOP = 780
FONT_SIZE = 11
LEADING = 18
CHARS_PER_LINE = 38
LINES_PER_PAGE = 38


def _u16(data: bytes, offset: int) -> int:
    return struct.unpack_from(">H", data, offset)[0]


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from(">I", data, offset)[0]


class TrueTypeFont:
    def __init__(self, path: Path) -> None:
        self.data = path.read_bytes()
        self.tables = self._read_tables()
        head = self.tables["head"]
        self.units_per_em = _u16(self.data, head + 18)
        self.num_glyphs = _u16(self.data, self.tables["maxp"] + 4)
        self.number_of_hmetrics = _u16(self.data, self.tables["hhea"] + 34)
        self.cmap = self._read_cmap()
        hmtx = self.tables["hmtx"]
        self.widths: list[int] = []
        last = 0
        for glyph in range(self.num_glyphs):
            if glyph < self.number_of_hmetrics:
                last = _u16(self.data, hmtx + glyph * 4)
            self.widths.append(last)

    def _read_tables(self) -> dict[str, int]:
        count = _u16(self.data, 4)
        tables: dict[str, int] = {}
        for index in range(count):
            record = 12 + index * 16
            tag = self.data[record : record + 4].decode("latin-1")
            tables[tag] = _u32(self.data, record + 8)
        return tables

    def _read_cmap(self) -> dict[int, int]:
        cmap_offset = self.tables["cmap"]
        count = _u16(self.data, cmap_offset + 2)
        candidates: list[int] = []
        for index in range(count):
            record = cmap_offset + 4 + index * 8
            platform = _u16(self.data, record)
            encoding = _u16(self.data, record + 2)
            offset = _u32(self.data, record + 4)
            if (platform, encoding) in ((3, 10), (3, 1), (0, 4), (0, 3), (0, 6)):
                candidates.append(cmap_offset + offset)
        for offset in candidates:
            fmt = _u16(self.data, offset)
            if fmt == 4:
                return self._parse_format4(offset)
            if fmt == 12:
                return self._parse_format12(offset)
        raise RuntimeError("字体缺少可用的 Unicode cmap")

    def _parse_format4(self, offset: int) -> dict[int, int]:
        seg_count = _u16(self.data, offset + 6) // 2
        end_codes = offset + 14
        start_codes = end_codes + seg_count * 2 + 2
        id_deltas = start_codes + seg_count * 2
        id_range_offsets = id_deltas + seg_count * 2
        mapping: dict[int, int] = {}
        for segment in range(seg_count):
            end = _u16(self.data, end_codes + segment * 2)
            start = _u16(self.data, start_codes + segment * 2)
            delta = _u16(self.data, id_deltas + segment * 2)
            range_offset = _u16(self.data, id_range_offsets + segment * 2)
            if start == 0xFFFF and end == 0xFFFF:
                continue
            for code in range(start, end + 1):
                if range_offset == 0:
                    glyph = (code + delta) & 0xFFFF
                else:
                    address = id_range_offsets + segment * 2 + range_offset + 2 * (code - start)
                    if address + 2 > len(self.data):
                        continue
                    glyph = _u16(self.data, address)
                    if glyph:
                        glyph = (glyph + delta) & 0xFFFF
                if glyph:
                    mapping[code] = glyph
        return mapping

    def _parse_format12(self, offset: int) -> dict[int, int]:
        groups = _u32(self.data, offset + 12)
        mapping: dict[int, int] = {}
        for index in range(groups):
            record = offset + 16 + index * 12
            start = _u32(self.data, record)
            end = _u32(self.data, record + 4)
            glyph = _u32(self.data, record + 8)
            for code in range(start, end + 1):
                mapping[code] = glyph + (code - start)
        return mapping

    def glyph(self, char: str) -> int:
        return self.cmap.get(ord(char), 0)


@dataclass
class _Object:
    number: int
    body: bytes


class PdfBuilder:
    def __init__(self) -> None:
        self.objects: dict[int, bytes] = {}
        self.next_number = 1

    def reserve(self) -> int:
        number = self.next_number
        self.next_number += 1
        return number

    def set(self, number: int, body: bytes) -> int:
        self.objects[number] = body
        return number

    def add(self, body: bytes) -> int:
        number = self.reserve()
        self.objects[number] = body
        return number

    def stream(self, dictionary: str, data: bytes, compress: bool = True) -> bytes:
        if compress:
            payload = zlib.compress(data, 9)
            return (
                f"<< {dictionary} /Filter /FlateDecode /Length {len(payload)} >>\nstream\n".encode()
                + payload
                + b"\nendstream"
            )
        return (
            f"<< {dictionary} /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream"
        )

    def build(self, root: int, info: int | None = None) -> bytes:
        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        offsets: dict[int, int] = {}
        for number in range(1, self.next_number):
            body = self.objects[number]
            offsets[number] = len(out)
            out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
        xref_offset = len(out)
        size = self.next_number
        out += f"xref\n0 {size}\n".encode()
        out += b"0000000000 65535 f \n"
        for number in range(1, size):
            out += f"{offsets[number]:010d} 00000 n \n".encode()
        trailer = f"<< /Size {size} /Root {root} 0 R"
        if info:
            trailer += f" /Info {info} 0 R"
        trailer += " >>"
        out += f"trailer\n{trailer}\nstartxref\n{xref_offset}\n%%EOF\n".encode()
        return bytes(out)


def _wrap(text: str, width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            lines.append("")
            continue
        current = ""
        for char in paragraph:
            current += char
            if len(current) >= width:
                lines.append(current)
                current = ""
        if current:
            lines.append(current)
    return lines


def _hex_text(font: TrueTypeFont, text: str) -> str:
    return "".join(f"{font.glyph(char):04X}" for char in text)


def build_pdf(*, title: str, blocks: list[str], font_path: Path | None = None) -> bytes:
    font_path = font_path or next((path for path in FONT_CANDIDATES if path.exists()), None)
    if font_path is None:
        raise RuntimeError("找不到可嵌入的中文字体")
    font = TrueTypeFont(font_path)

    lines: list[str] = [title, ""]
    for block in blocks:
        if block == "__PAGE_BREAK__":
            while len(lines) % LINES_PER_PAGE:
                lines.append("")
            continue
        lines.extend(_wrap(block, CHARS_PER_LINE))
        lines.append("")
    pages = [lines[index : index + LINES_PER_PAGE] for index in range(0, len(lines), LINES_PER_PAGE)]

    builder = PdfBuilder()
    font_file = builder.add(
        builder.stream(f"/Length1 {len(font.data)}", font.data, compress=True)
    )
    descriptor = builder.add(
        (
            "<< /Type /FontDescriptor /FontName /DemoCJK /Flags 4 "
            "/FontBBox [-200 -250 1100 900] /ItalicAngle 0 /Ascent 880 /Descent -120 "
            f"/CapHeight 700 /StemV 80 /FontFile2 {font_file} 0 R >>"
        ).encode()
    )
    cid_font = builder.add(
        (
            "<< /Type /Font /Subtype /CIDFontType2 /BaseFont /DemoCJK "
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
            f"/FontDescriptor {descriptor} 0 R /DW 1000 /CIDToGIDMap /Identity >>"
        ).encode()
    )

    used = {ord(char): font.glyph(char) for page in pages for line in page for char in line if char}
    pairs = {glyph: code for code, glyph in used.items() if glyph}
    cmap_lines = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<0000> <FFFF>",
        "endcodespacerange",
    ]
    items = list(pairs.items())
    for start in range(0, len(items), 100):
        chunk = items[start : start + 100]
        cmap_lines.append(f"{len(chunk)} beginbfchar")
        for glyph, code in chunk:
            cmap_lines.append(f"<{glyph:04X}> <{code:04X}>")
        cmap_lines.append("endbfchar")
    cmap_lines.extend(["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"])
    to_unicode = builder.add(
        builder.stream("", "\n".join(cmap_lines).encode(), compress=True)
    )
    type0_font = builder.add(
        (
            "<< /Type /Font /Subtype /Type0 /BaseFont /DemoCJK /Encoding /Identity-H "
            f"/DescendantFonts [{cid_font} 0 R] /ToUnicode {to_unicode} 0 R >>"
        ).encode()
    )

    pages_number = builder.reserve()
    page_numbers: list[int] = []
    for page_lines in pages:
        content_lines = ["BT", f"/F1 {FONT_SIZE} Tf", f"1 0 0 1 {MARGIN_X} {MARGIN_TOP} Tm", f"{LEADING} TL"]
        for line in page_lines:
            if line:
                content_lines.append(f"<{_hex_text(font, line)}> Tj")
            content_lines.append("T*")
        content_lines.append("ET")
        content = "\n".join(content_lines).encode()
        content_number = builder.add(builder.stream("", content, compress=True))
        page_number = builder.add(
            (
                f"<< /Type /Page /Parent {pages_number} 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
                f"/Resources << /Font << /F1 {type0_font} 0 R >> >> /Contents {content_number} 0 R >>"
            ).encode()
        )
        page_numbers.append(page_number)
    kids = " ".join(f"{number} 0 R" for number in page_numbers)
    builder.set(
        pages_number,
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_numbers)} >>".encode(),
    )
    catalog = builder.add(f"<< /Type /Catalog /Pages {pages_number} 0 R >>".encode())
    # PDF 文本字符串默认 PDFDocEncoding 不能表示中文，用 UTF-16BE 十六进制字符串。
    title_hex = "FEFF" + title.encode("utf-16-be").hex().upper()
    info = builder.add(
        f"<< /Producer (CourseQA synthetic corpus generator) /Title <{title_hex}> >>".encode()
    )
    return builder.build(catalog, info)


def write_pdf(path: Path, *, title: str, blocks: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(build_pdf(title=title, blocks=blocks))
    return path
