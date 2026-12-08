"""512 维嵌入向量的自适应列类型。

生产环境使用 pgvector 的 `vector(512)` 列并在 SQL 内做精确余弦排序；
当数据库未安装 pgvector 扩展时（例如无扩展的本地 PostgreSQL），迁移与运行时
自动降级为 `float8[]` 列，由应用层对快照候选做 numpy 精确余弦排序。
两种模式语义一致：均为精确检索，不使用近似索引。

向量模式是进程级全局状态，由应用 lifespan、worker 启动与测试夹具在
建立引擎后调用 `detect_vector_mode` 探测并设定。
"""

from __future__ import annotations

import threading
from typing import Any, Literal

from sqlalchemy import Float, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.types import TypeDecorator

VectorMode = Literal["pgvector", "array"]

_mode_lock = threading.Lock()
_current_mode: VectorMode = "array"


def current_vector_mode() -> VectorMode:
    with _mode_lock:
        return _current_mode


def set_vector_mode(mode: VectorMode) -> None:
    global _current_mode
    with _mode_lock:
        _current_mode = mode


async def detect_vector_mode(connection: AsyncConnection) -> VectorMode:
    """探测数据库是否可用 pgvector 扩展并记录全局模式。"""
    row = await connection.execute(
        text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
    )
    mode: VectorMode = "pgvector" if row.scalar() else "array"
    set_vector_mode(mode)
    return mode


class EmbeddingVector(TypeDecorator[Any]):
    """按当前模式呈现为 vector(512) 或 float8[512] 的嵌入列类型。"""

    cache_ok = True
    impl = ARRAY(Float())
    DIMENSION = 512

    def load_dialect_impl(self, dialect):
        if current_vector_mode() == "pgvector":
            from pgvector.sqlalchemy import Vector

            return dialect.type_descriptor(Vector(self.DIMENSION))
        return dialect.type_descriptor(ARRAY(Float()))

    def process_result_value(self, value: Any, dialect) -> Any:
        return value
