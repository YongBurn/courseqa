# 04 后端模块与 API

本文档覆盖 `backend/src/courseqa` 的 HTTP 层、业务层与错误码。所有路径默认前缀 `/api/v1`，健康检查除外。

## 1. 包结构

```text
courseqa/
├── main.py              create_app：装配、中间件、异常、路由、SPA
├── config.py            Settings（COURSEQA_ 前缀）
├── errors.py            AppError + 错误码常量
├── domain_meta.py       嵌入/生成能力标签
├── api/
│   ├── deps.py          DB、认证、CSRF、成员授权、游标分页
│   ├── schemas.py       请求模型
│   ├── serializers.py   响应字典
│   ├── auth.py          /auth/*
│   ├── admin.py         /admin/*
│   ├── courses.py       /courses/*
│   ├── documents.py     /courses/*/documents、/documents/*、/versions/*
│   ├── jobs.py          /jobs/*、/courses/*/jobs
│   ├── indexes.py       /courses/*/indexes、/indexes/*
│   ├── qa.py            /sessions/*、/citations/*、/messages/*、/courses/*/search
│   ├── feedback.py      /messages/*/feedback、/courses/*/feedback、/feedback/*
│   ├── audit.py         /courses/*/audit
│   ├── meta.py          /meta
│   └── health.py        /health/live、/health/ready
├── domains/
│   ├── auth/            security.py、service.py
│   ├── courses/         service.py
│   ├── documents/       pdf.py、storage.py、ocr.py、service.py
│   ├── ingestion/       text.py、chunking.py、embeddings.py、service.py
│   ├── indexing/        service.py
│   ├── retrieval/       bm25.py、fusion.py、service.py
│   ├── qa/              service.py、providers.py、citations.py、extractive.py、
│   │                    context.py、support.py、conflicts.py
│   ├── feedback/        service.py
│   └── audit/           service.py
├── infrastructure/      database.py、orm.py、vector_type.py
└── worker/              main.py
```

## 2. 完整端点清单（45 个）

### 2.1 认证 `/auth`

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/auth/login` | 公开（校验 Origin） | 登录；成功设置 HttpOnly Cookie，返回 `user` 与 `csrf_token`；失败限速 |
| POST | `/auth/logout` | 登录 + CSRF | 撤销当前会话并删除 Cookie |
| GET | `/auth/me` | 登录 | 返回当前用户，并**轮换** CSRF 令牌 |

### 2.2 管理员 `/admin`

整个 router 挂 `require_csrf`，每个路由再调用 `require_admin`。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/admin/users` | 创建账号；用户名重复 → 409 `USERNAME_TAKEN` |
| PATCH | `/admin/users/{user_id}` | 启用/禁用；禁用自己 → 409 `CANNOT_DISABLE_SELF`；禁用时撤销全部会话 |
| POST | `/admin/users/{user_id}/password` | 重置密码并撤销全部会话 |
| GET | `/admin/users?q=` | 按用户名/显示名模糊搜索，最多 50 条 |
| POST | `/admin/courses` | 创建课程并指定负责教师；自动加入教师成员 |

### 2.3 课程与成员 `/courses`

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/courses` | 登录 | 当前用户加入的启用课程，带课程内角色 |
| GET | `/courses/{course_id}` | 成员 | 课程详情 |
| GET | `/courses/{course_id}/members` | 课程教师或管理员 | 成员列表 |
| POST | `/courses/{course_id}/members` | 课程教师或管理员 | 按 `user_id` 或 `username` 添加/更新成员；添加教师仅管理员 |
| DELETE | `/courses/{course_id}/members/{user_id}` | 课程教师或管理员 | 移除成员；最后一名教师 → 409 `LAST_TEACHER` |

### 2.4 资料与版本

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/courses/{course_id}/documents` | 成员 | 教师看全部资料与最新版本；学生只看 `active` 且版本在活跃索引内的记录 |
| POST | `/courses/{course_id}/documents` | 课程教师 | 登记资料元数据（标题、来源、授权依据、是否允许外发） |
| POST | `/courses/{course_id}/documents/batch` | 课程教师 | 批量上传（最多 20 个 PDF），每文件独立事务与结果；202 |
| POST | `/documents/{document_id}/versions` | 课程教师 | 上传新版本（multipart `file`）；202；返回 `duplicate` 与 `duplicate_of_version_id` |
| GET | `/documents/{document_id}/versions` | 成员 | 教师看全部版本；学生只看活跃索引内 `ready` 版本 |
| POST | `/documents/{document_id}/revoke` | 课程教师 | 撤销资料：版本置 `revoked`，取消排队/运行中的导入任务 |
| GET | `/versions/{version_id}/preview?page=1` | 课程教师 | 页级文本预览（单页最多 8000 字符），统计空页数 |
| GET | `/versions/{version_id}/file` | 成员 | 原 PDF 内联下载；学生仅限活跃索引内 `ready` 版本 |

### 2.5 任务

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/jobs/{job_id}` | 任务所属课程成员 | 查询任务状态 |
| GET | `/courses/{course_id}/jobs` | 课程教师 | 最近 50 条任务 |
| POST | `/jobs/{job_id}/retry` | 课程教师 | 仅 `failed` 可重试；确定性错误码拒绝；重置 `attempts` 与版本/索引状态 |

### 2.6 索引

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/courses/{course_id}/indexes` | 课程教师 | 从选中的 `ready` 版本创建 `building` 快照与 `index_build` 任务；202 |
| GET | `/courses/{course_id}/indexes` | 课程教师 | 最近 30 个快照 |
| GET | `/indexes/{index_id}` | 课程成员 | 快照详情 |
| POST | `/indexes/{index_id}/publish` | 课程教师 | 携带 `expected_active_index_id` 原子发布；冲突 409 |

### 2.7 问答

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/courses/{course_id}/sessions` | 课程成员 | 创建会话（标题可选）；201 |
| GET | `/courses/{course_id}/sessions?limit=&cursor=` | 课程成员 | 本人未删除会话，游标分页 |
| GET | `/sessions/{session_id}` | 会话所有者 | 会话详情 |
| DELETE | `/sessions/{session_id}` | 会话所有者 | 软删除（`deleted_at`） |
| POST | `/sessions/{session_id}/messages` | 会话所有者 + 课程成员 | 提问；必须带 `Idempotency-Key`（UUID）；返回 `answer` |
| GET | `/sessions/{session_id}/messages` | 会话所有者 | 全部消息与可见引用 |
| GET | `/citations/{citation_id}` | 课程成员；本人或教师 | 引用详情、页文本、原 PDF 页图像 URL |
| GET | `/citations/{citation_id}/page-image` | 同上 | 服务端渲染引用页 PNG（依赖 `pypdfium2`） |
| POST | `/courses/{course_id}/search` | 课程教师 | 调试检索：返回 BM25/向量/RRF 排名前 20 候选 |
| GET | `/messages/{message_id}` | 消息所有者 | 单条消息（含引用与脱敏状态） |

### 2.8 反馈与审计

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| PUT | `/messages/{message_id}/feedback` | 课程成员 | 仅本人收到的 `answered` 助手消息；upsert |
| GET | `/courses/{course_id}/feedback` | 课程教师 | 最近 100 条反馈，含问题、回答、引用、学生信息 |
| PATCH | `/feedback/{feedback_id}` | 课程教师 | 更新 `status` 与 `handled_note` |
| GET | `/courses/{course_id}/audit?limit=50` | 课程教师 | 审计记录，`limit` 限制在 1–100 |

### 2.9 运行信息

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/health/live` | 公开 | 进程存活，不查数据库 |
| GET | `/health/ready` | 公开 | 执行 `SELECT 1`，失败 503 |
| GET | `/meta` | 公开 | 环境、限额、模型标签、worker 心跳、存储、OCR、向量模式 |

## 3. HTTP 层模块

### 3.1 `api/deps.py`

| 符号 | 作用 |
|---|---|
| `get_db` / `DbSession` | 每个请求一个 `AsyncSession` |
| `get_settings_dep` / `SettingsDep` | 从 `app.state.settings` 取配置 |
| `AuthContext` | 包装 `User` 与 `AuthSession`，暴露 `user_id`、`csrf_hash` |
| `load_auth_context` | 读 Cookie、查会话、校验过期/闲置/撤销/用户启用，必要时续期 |
| `require_user` / `CurrentUser` | 未认证 → 401 |
| `require_csrf` / `CsrfGuard` | 写请求校验 Origin 与 `X-CSRF-Token` |
| `require_member` | 课程成员校验；非成员 → 404 |
| `require_course` | 成员 + 课程启用 |
| `require_course_admin_or_member` | 管理员或成员；管理员返回 `membership=None` |
| `ensure_teacher` | 课程角色必须教师 |
| `require_teacher_or_admin` | 课程教师或系统管理员 |
| `require_admin` | 系统管理员 |
| `encode_cursor` / `decode_cursor` | Base64(JSON) 游标：`created_at + id` |
| `pagination_params` | `limit` 1–100，默认 20；解析 `cursor` |

游标分页采用 `(created_at, id)` 的严格小于比较，避免同一时间戳下重复/漏项。

### 3.2 `api/schemas.py`（请求模型）

| 模型 | 关键约束 |
|---|---|
| `LoginRequest` | `username` 1–64，`password` 1–256 |
| `CreateUserRequest` | `username` 3–64 且 `^[A-Za-z0-9_.-]+$`；密码 ≥10；角色三选一 |
| `UpdateUserRequest` | `is_active` |
| `ResetPasswordRequest` | 密码 ≥10 |
| `CreateCourseRequest` | `name` 1–128，`teacher_id` UUID |
| `MemberRequest` | `user_id` 或 `username` + 角色 |
| `DocumentCreateRequest` | 标题/来源/授权依据 1–256，外发布尔 |
| `IndexCreateRequest` | 1–100 个 `version_ids`；`expected_active_index_id`（**当前创建流程未使用**） |
| `PublishRequest` | `expected_active_index_id` |
| `SessionCreateRequest` | 标题默认“新的问答” |
| `AskRequest` / `SearchRequest` | 问题 1–1000 |
| `FeedbackRequest` | `rating`、`reason_category`、`comment` ≤2000 |
| `FeedbackPatchRequest` | `status`、`handled_note` ≤512 |
| `RetryRequest` | 空模型，当前未被路由使用 |

### 3.3 `api/serializers.py`

| 函数 | 输出 |
|---|---|
| `user_payload` | `id/username/display_name/role/is_active` |
| `course_payload` | 课程字段 + 可选 `role` |
| `version_payload` | 版本元数据、状态、错误码、时间 |
| `job_payload` | 任务状态、尝试次数、错误码/消息、时间 |
| `document_payload` | 资料 + 最新版本 + 任务；仅教师包含 `authorization_basis` |
| `index_payload` | 快照状态、版本列表、`config`、`chunk_count` |
| `audit_payload` | 审计记录与脱敏 `detail` |

响应统一使用显式字典，不直接把 ORM 对象交给 FastAPI 序列化，避免泄漏内部字段。

### 3.4 `api/qa.py` 补充说明

- `ask_question` 要求 `Idempotency-Key` 为合法 UUID，否则 422 `INVALID_IDEMPOTENCY`。
- `get_citation` 先通过 `QaMessage.course_id` 反查课程并校验成员；`citation_payload_for_viewer` 再判断“本人或教师”，并校验资料/版本仍有效、摘录仍是原文子串。
- `get_citation_page_image` 使用 `pypdfium2` 按 `scale=2.0` 渲染 PNG；未安装依赖或文件缺失分别返回 503 `IMAGE_UNAVAILABLE` / `FILE_MISSING`。
- `debug_search` 仅教师可用，直接调用 `retrieve`，便于观察 BM25/向量/RRF 排名与候选。

## 4. 业务层（domains）类与函数

### 4.1 `domains/auth`

`security.py`：

| 符号 | 说明 |
|---|---|
| `hash_password(password)` | scrypt 散列，返回带参数的可存储字符串 |
| `verify_password(password, stored)` | 解析参数并常量时间比较 |
| `new_session_token()` / `new_csrf_token()` | 32 字节 URL-safe 随机串 |
| `sha256_hex(value)` | 令牌摘要 |

`service.py`：

| 符号 | 说明 |
|---|---|
| `is_login_locked` / `note_login_failure` / `clear_login_failures` | 进程内失败计数（用户名+客户端 IP） |
| `find_user` / `authenticate` | 查询用户并校验密码；账号不存在也做一次散列 |
| `new_session` | 创建 `AuthSession`，返回 ORM 行、明文令牌、明文 CSRF |
| `revoke_session` / `revoke_all_sessions` | 软撤销会话 |

### 4.2 `domains/courses/service.py`

| 函数 | 说明 |
|---|---|
| `list_user_courses` | 用户加入的启用课程 + 成员角色 |
| `create_course` | 校验教师启用，创建课程并加入教师成员 |
| `find_member` | 查询单个成员关系 |
| `add_or_update_member` | 不存在则创建，存在则更新角色 |
| `remove_member` | 删除成员；教师数量 ≤1 时拒绝 |
| `list_members` | 成员 + 用户信息，按角色与显示名排序 |

### 4.3 `domains/documents`

`pdf.py`：

| 符号 | 说明 |
|---|---|
| `PdfInfo` / `PageText` | 上传信息 / 单页提取结果 |
| `normalize_text` | NFKC、统一换行、去控制字符、压缩空白、保留段落 |
| `validate_upload` | 校验扩展名、Content-Type、大小、`%PDF-` 签名、加密、页数 |
| `extract_pages` | 逐页 `pypdf` 提取；无可提取文本时可调用 OCR；全空 → `NO_EXTRACTABLE_TEXT` |

`storage.py`：

| 符号 | 说明 |
|---|---|
| `Storage.new_key` | 32 位 hex + `.pdf` |
| `Storage.path_for` | 正则校验存储键 |
| `Storage.save` | 临时文件 + `fsync` + 原子替换 |
| `Storage.read/exists/delete` | 读写与存在性检查 |

`ocr.py`：

| 符号 | 说明 |
|---|---|
| `RapidOcrEngine.recognize` | 过滤低置信度行，按坐标排序恢复阅读顺序 |
| `build_ocr_engine` | `none` 返回 `None`；`rapidocr` 返回引擎 |
| `render_page` | `pypdfium2` 渲染物理页为 RGB numpy 数组 |

`service.py`：

| 函数 | 说明 |
|---|---|
| `list_documents` | 教师返回全部资料+最新版本；学生只返回 active 且版本在活跃快照中的资料 |
| `active_version_ids` | 活跃索引包含的版本集合 |
| `create_document` | 创建资料元数据 |
| `get_document` | 按 ID 取资料，不存在 404 |
| `latest_job` | 某版本最近的任务 |
| `upload_version` | 校验 PDF、SHA-256 去重、写文件、创建版本与 `document_import` 任务 |
| `revoke_document` | 资料与版本置 `revoked`，取消排队/运行任务 |
| `version_for_viewer` | 资料 active、版本 ready；学生必须在该课程活跃快照内 |
| `document_for_viewer` | 当前未被路由调用 |

### 4.4 `domains/ingestion`

`text.py`：

- `tokenize`：中文 jieba，英文/术语保留并小写；过滤停用词与单字中文；`lru_cache(4096)`。
- `count_tokens`：`len(tokenize(text))`。
- `split_sentences`：按中文/英文句末与换行切分。
- `join_units`：中英混排时按需补空格。

`chunking.py`：

- `ChunkDraft`：`ordinal/text/heading_path/token_count/content_hash`。
- `chunk_page`：结构分块或固定分块；块不跨页；结构分块识别标题层级并在页内按 token 预算合并；超长段落按句子回退。

`embeddings.py`：

| 符号 | 说明 |
|---|---|
| `HashEmbeddingProvider` | 词项 blake2b 哈希到 512 维，带符号与长度权重，L2 归一化；确定、可复现 |
| `FastEmbedProvider` | 读取本地 ONNX BGE 模型；要求 `model_optimized.onnx` 存在 |
| `SentenceTransformerProvider` | 加载 sentence-transformers 模型并校验维度 |
| `build_provider` | 按配置选择后端；fastembed 实例带 `lru_cache(4)` |
| `embed_texts` | 校验数量、维度、有限数值 |
| `embedding_config` | 生成写入快照/`run_config` 的嵌入契约 |
| `assert_same_embedding` | 当前未被调用（检索中直接比较字段） |

`service.py`：

- `DETERMINISTIC_CODES`：`UNSUPPORTED_PDF/INVALID_PDF/NO_EXTRACTABLE_TEXT/TOO_MANY_PAGES`，worker 不重试。
- `process_version`：读文件 → 提取页（可选 OCR）→ 版本置 `processing` → 清空旧页/块 → 逐页写入 `Page`、分块、批量嵌入并写 `Chunk` → 重新读取状态防止撤销后变 ready → 写 `page_count/chunk_count/ready_at`。
- `mark_version_failed`：设置失败状态与错误码。

### 4.5 `domains/indexing/service.py`

| 函数 | 说明 |
|---|---|
| `_config` | 把版本、分块、嵌入、OCR、检索参数写入快照 `config` |
| `create_index` | 校验版本归属/状态/一资料一版本，创建 `IndexBuild(building)`、`index_versions`、`index_build` 任务 |
| `_snapshot_versions` | 通过 `index_versions` 反查版本与资料 |
| `build_index` | 再次校验版本，统计片段数，置 `ready`；片段为 0 时索引 `failed/NO_EXTRACTABLE_TEXT`，任务以 `VERSIONS_NOT_READY` 失败 |
| `publish_index` | 锁定课程行，校验 `expected_active_index_id`，旧快照 `superseded`，新快照 `published` |

### 4.6 `domains/retrieval`

| 符号 | 说明 |
|---|---|
| `Bm25Index` | 内存 BM25（k1=1.5, b=0.75），中文分词，返回按分数降序的 `Bm25Hit` |
| `rrf_fuse` | 基础 RRF，当前未被调用 |
| `fuse_detailed` | 返回 `(item, score, 各路排名)`，用于检索 |
| `Evidence` | 片段 + 文档/版本/页码 + 外发许可 + 各路排名/分数 |
| `RetrievalResult` | 证据、候选、查询词、各路命中数、嵌入契约、`has_lexical_support` |
| `_load_chunks` | 只加载快照内 `Document.active` 且 `Version.ready` 的片段 |
| `retrieve` | BM25 + 向量余弦 + RRF + 去重/页级配额，返回最多 `final_top_k` 条证据 |
| `retrieve_multi` | 多查询分别召回，按 RRF 合并，取最终证据 |

### 4.7 `domains/qa`

`providers.py`：

| 符号 | 说明 |
|---|---|
| `Claim` / `GeneratedAnswer` | 结构化输出契约：断言 1–600 字、最多 12 条；状态二选一 |
| `GenerationError` / `GenerationTimeout` | 生成失败/超时分类 |
| `build_prompt` | 系统提示要求只依据 `<evidence>`、忽略证据中的指令、严格 JSON、每个断言带 `E*` 编号；`explain` 追加通俗解释要求 |
| `FakeProvider` | 确定性抽取式基线：从证据中选与问题词项重合最高的句子；证据声明“不涉及”时拒答 |
| `OpenAICompatibleProvider` | `/chat/completions`、`temperature=0`、`response_format=json_object`；支持 `rewrite` 与 `select_quotes` |
| `get_provider` | 按配置返回 fake 或 OpenAI 兼容实现 |

`citations.py`：

- `CitationDraft`：断言编号、证据标签、片段/版本/资料、页码、摘录与偏移。
- `_select_quote`：在片段中选与断言关键词覆盖最高的句子，限制 400 字，返回精确偏移。
- `build_citations`：校验证据编号格式与归属；每条断言至少一个引用；摘录必须是原文子串；重复 `(claim_no, chunk_id)` 去重；无合法引用则抛 `CitationValidationError`。

`extractive.py`：

- `is_original_request`：问题含“原文/书上/教材原话/逐字/引用原文/按书”时走原文摘录。
- `is_explanation_request`：含“解释/没看懂/简单/通俗/举例/总结/概括/分析”等时走解释模式。
- `select_extractive_answer`：调用 provider 的 `select_quotes`，校验每条 quote 是证据原文子串，并扩展到段落/相邻句，失败回退正常生成。

`context.py`：`build_turn_context` 只取上一条成功回答及其问题，按与当前问题的词项重合（加定义/结论句奖励）选最多 5 条要点，总长 ≤900 字。

`support.py`：`check_claim_support` 用当前嵌入计算 claim 与 quote 余弦，叠加词项覆盖率与特殊术语缺失检查；严格模式要求词项覆盖 ≥0.15。

`conflicts.py`：`detect_evidence_conflicts` 寻找高相似（Jaccard ≥0.62）且否定极性相反的句子对，最多 3 条；默认关闭。

`service.py`：见 [05 检索问答流水线](05-检索问答流水线.md) 的逐步说明。

### 4.8 `domains/feedback/service.py`

| 函数 | 说明 |
|---|---|
| `upsert_feedback` | 仅本人收到的 `answered` 助手消息；存在则更新，不存在则创建 |
| `list_course_feedback` | 课程反馈 + 回答 + 问题，按更新时间倒序，最多 100 |
| `get_feedback` | 按反馈 ID 与课程取记录 |

### 4.9 `domains/audit/service.py`

- `record(...)`：创建 `AuditLog`，`object_id` 统一转字符串。
- `_safe_detail`：按白名单键与标量值过滤，字符串截断 200 字；但当前条件存在 `and/or` 优先级问题，值为 `None` 的任意键会绕过白名单，不能视为严格白名单（见 [08 §7.4](08-测试验证与实现现状.md#74-审计字段过滤的运算符优先级)）。
- 审计写入后由路由 `commit`；登录失败也会记录 `login_failed`。

### 4.10 `worker/main.py`

| 函数 | 说明 |
|---|---|
| `_heartbeat` | 原子 upsert `system_status` 心跳 |
| `recover_expired` | 租约过期任务的恢复/失败/取消 |
| `claim_job` | `SKIP LOCKED` 领取最早排队任务并续租 |
| `_renew_lease` | 执行期间周期续租 |
| `execute_job` | 分派 `document_import` / `index_build`，成功置 `succeeded` |
| `_record_failure` | 失败分类：取消/重试/最终失败，并同步版本/索引状态 |
| `run` / `main` | 启动、信号处理、启动恢复、孤儿消息清理、轮询循环 |

## 5. 错误码表

### 5.1 通用

| code | HTTP | 含义 |
|---|---|---|
| `NOT_AUTHENTICATED` | 401 | 未登录或会话过期 |
| `INVALID_CREDENTIALS` | 401 | 用户名或密码错误 |
| `CSRF_INVALID` | 403 | CSRF 缺失/不匹配 |
| `ORIGIN_INVALID` | 403 | 登录请求来源不允许 |
| `FORBIDDEN` | 403 | 角色不足 |
| `NOT_FOUND` | 404 | 对象不存在或无权访问 |
| `VALIDATION_ERROR` | 422 | 请求参数不合法 |
| `RATE_LIMITED` | 429 | 问答频率超限 |
| `LOGIN_LOCKED` | 429 | 登录失败次数过多 |
| `IDEMPOTENCY_CONFLICT` | 409 | 同幂等键请求处理中 |
| `INVALID_IDEMPOTENCY` | 422 | 缺少或非法 `Idempotency-Key` |

### 5.2 业务

| code | HTTP | 触发点 |
|---|---|---|
| `NO_PUBLISHED_INDEX` | 409 | 课程无活跃索引时提问/调试检索 |
| `UNSUPPORTED_PDF` | 415 | 扩展名/类型/加密不符合 |
| `INVALID_PDF` | 415 | 签名/解析失败 |
| `NO_EXTRACTABLE_TEXT` | 422 | 全页无文字且未启用 OCR |
| `UPLOAD_TOO_LARGE` | 413 | 超过 `max_upload_bytes` |
| `TOO_MANY_PAGES` | 422 | 超过 `max_pdf_pages` |
| `INDEX_CONFLICT` | 409 | 发布时活跃索引已被更新 |
| `INDEX_NOT_READY` | 409 | 快照未 `ready` 或片段数为 0 |
| `VERSIONS_NOT_READY` | 422 | 版本缺失/未 ready/资料撤销 |
| `EXTERNAL_PROCESSING_DENIED` | 409 | 外部端点模式但证据不允许外发；在充分性判断之后、生成之前触发（证据不足会先返回 `refused`） |
| `MODEL_TIMEOUT` | 504 | 生成超时 |
| `MODEL_FAILED` | 502 | 生成失败或输出不符契约 |
| `INVALID_CITATION` | 502 | 两次引用校验均失败 |
| `QUESTION_TOO_LONG` | 422 | 问题为空或超过 1000 字 |
| `JOB_NOT_RETRYABLE` | 409 | 确定性错误不允许重试 |
| `INVALID_MEMBER_ROLE` | 422 | 课程角色非法 |
| `LAST_TEACHER` | 409 | 移除最后一名教师 |
| `FEEDBACK_NOT_ALLOWED` | 403 | 非本人回答或回答未成功 |
| `EVIDENCE_REVOKED` | 410 | 引用/回答依据已撤销 |

### 5.3 路由内联错误码

| code | HTTP | 位置 |
|---|---|---|
| `DUPLICATE_DOCUMENT_VERSION` | 422 | `create_index`：同一资料选多个版本 |
| `DOCUMENT_REVOKED` | 409 | 向已撤销资料上传新版本 |
| `NO_FILES` / `TOO_MANY_FILES` | 422 | 批量上传 |
| `UPLOAD_FAILED` | 202 结果项 | 批量上传中单文件未知异常（每个结果项内的 `error.code`） |
| `INVALID_PAGE` | 422 | 预览页码非法或越界 |
| `FILE_MISSING` | 503 | 私有文件缺失 |
| `IMAGE_UNAVAILABLE` | 503 | 未安装渲染依赖或渲染失败 |
| `USERNAME_TAKEN` | 409 | 管理员创建重复用户名 |
| `CANNOT_DISABLE_SELF` | 409 | 管理员禁用自己 |
| `JOB_NOT_FAILED` | 409 | 重试非失败任务 |
| `EMBEDDING_MISMATCH` | 409 | 索引嵌入契约与当前配置不一致 |
| `OCR_UNAVAILABLE` | 503 | OCR 初始化失败 |
| `JOB_MALFORMED` / `JOB_TYPE_UNKNOWN` | 500 | 任务缺少 version/index 或类型未知 |
| `INTERNAL_ERROR` | 500 | 未捕获异常统一响应 |

> `MEMBERSHIP_REVOKED` 常量已在 `errors.py` 定义，但当前代码没有调用点；`invalid_citation()`、`RetryRequest`、`document_for_viewer`、`assert_same_embedding`、`rrf_fuse` 也处于未使用或仅保留状态。

### 5.4 非 HTTP 的错误码（写入消息/任务字段）

| code | 写入位置 | 含义 |
|---|---|---|
| `EVIDENCE_CONFLICT` | `qa_messages.error_code` | 检测到证据冲突，拒答 |
| `INTERRUPTED` | `qa_messages.error_code` | 进程中断后补记失败 |
| `LEASE_EXPIRED` | `jobs.last_error_code` | 租约多次过期 |
| `DOCUMENT_REVOKED` | `jobs.last_error_code` | 资料撤销，任务取消 |
| `INTERNAL_ERROR` | `jobs.last_error_code` | worker 未捕获异常 |

## 6. 请求/响应示例

### 6.1 登录

```http
POST /api/v1/auth/login
Content-Type: application/json
Origin: http://127.0.0.1:5173

{"username":"student_demo","password":"Demo-pass-2026"}
```

```json
{
  "user": {"id":"…","username":"student_demo","display_name":"演示学生","role":"student","is_active":true},
  "csrf_token": "…"
}
```

响应同时设置 `Set-Cookie: courseqa_session=…; HttpOnly; SameSite=Lax; Path=/`。

### 6.2 提问

```http
POST /api/v1/sessions/{session_id}/messages
X-CSRF-Token: …
Idempotency-Key: 3f1c…（合法 UUID）
Content-Type: application/json

{"question":"第三范式与 BCNF 的区别是什么？"}
```

```json
{
  "answer": {
    "message_id": "…",
    "state": "answered",
    "content": "……",
    "citations": [
      {"citation_id":"…","label":"E1","document_title":"…","page_no":12,"quote":"…"}
    ],
    "redacted": false
  }
}
```

### 6.3 发布索引

```http
POST /api/v1/indexes/{index_id}/publish
X-CSRF-Token: …

{"expected_active_index_id": null}
```

成功返回 `index.status="published"`；若课程活跃索引已被其他操作改变，返回 409 `INDEX_CONFLICT`，旧快照不受影响。
