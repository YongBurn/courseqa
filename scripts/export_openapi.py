"""导出运行时 OpenAPI 文档到 docs/openapi.json（不启动服务器）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from courseqa.config import get_settings
from courseqa.main import create_app

app = create_app(get_settings())
schema = app.openapi()
target = ROOT / "docs" / "openapi.json"
target.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"已导出 {target}，路径数 {len(schema['paths'])}")
