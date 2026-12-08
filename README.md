# 课程资料混合检索与证据溯源问答系统

面向数据库原理课程的毕业设计原型。系统在授权课程范围内导入文本型 PDF，提供 BM25 + 向量混合检索、RRF 融合、受证据约束的结构化回答、页级引用与原 PDF 跳转，并实现课程成员授权、资料版本与撤销、持久导入任务、索引快照原子发布、问答历史、反馈、审计、离线评测与备份恢复验证。

> 当前状态：FR01–FR20 的 P0 主流程已实现并有自动化测试。仓库默认配置使用**合成语料**与开发替身模型/嵌入；本机部署已额外接入 DeepSeek 真实模型并完成问答与评测验证，但仍不代表真实课程语料或正式论文实验结论。真实资料、模型预算与实验数据需由部署者提供并在实际运行后记录。

## 技术结构

```text
Browser -> Vue 3/Nginx -> FastAPI -> PostgreSQL + pgvector(可用时)
                              ^              ^
                              |              |
                         API process     Worker process
                              |
                    应用私有文件目录（随机存储键）
```

- 后端：Python 3.12、FastAPI、SQLAlchemy 2 async、Alembic、asyncpg、pypdf、jieba、numpy。
- 前端：Vue 3、TypeScript、Vite、Vue Router（无 UI 框架依赖）。
- 数据：17 张业务/运行支撑表；UUID 主键；`timestamptz`；`chunks.embedding` 固定 512 维。
- 向量：数据库安装 pgvector 时使用 `vector(512)` 精确余弦排序；未安装时自动降级为 `float8[]` + 应用层 numpy 精确余弦。两种模式语义一致，不使用近似索引。
- 任务：PostgreSQL 持久任务 + 行锁 `SKIP LOCKED` + 租约续期 + 最多 3 次重试；确定性解析错误不重试。
- 快照：索引先构建为 `ready`，教师确认后携带 `expected_active_index_id` 原子发布；并发冲突返回 409 且不改变旧快照。

## 本地快速开始（Windows，便携 PostgreSQL）

前置：Python 3.12+、Node.js 20+、npm。仓库的 `.tools/pgsql` 为可选便携 PostgreSQL 17；没有时可使用系统 PostgreSQL 并安装 pgvector。

```powershell
# 1) 初始化并启动本机私有 PostgreSQL（127.0.0.1:5433）
python scripts/setup_local_pg.py setup

# 2) 准备后端虚拟环境
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"

# 3) 配置环境（根目录 .env）
#    便携库端口为 5433；Docker 使用 5432
Copy-Item ..\.env.example ..\.env
(Get-Content ..\.env) -replace '@localhost:5432', '@127.0.0.1:5433' | Set-Content ..\.env

# 4) 迁移 + 初始管理员 + 合成演示数据
python -m alembic upgrade head
$env:COURSEQA_ADMIN_PASSWORD = "请设置至少10位密码"
python ..\scripts\bootstrap.py --demo
python ..\scripts\seed_demo.py
```

启动 API、worker 与前端（三个终端）：

```powershell
# 终端 A（backend/）
python -m uvicorn courseqa.main:app --host 127.0.0.1 --port 8000

# 终端 B（backend/）
python -m courseqa.worker.main

# 终端 C（frontend/）
npm install
npm run dev
```

打开 `http://127.0.0.1:5173`。若已执行 `npm run build`，API 也会在 `http://127.0.0.1:8000/` 直接托管 `frontend/dist`，便于单进程演示；Docker 部署仍由 Nginx 提供静态文件。演示账号（仅本地演示，禁止用于真实部署）：

| 账号 | 密码 | 角色 |
|---|---|---|
| `admin` | 由 `COURSEQA_ADMIN_PASSWORD` 设定 | 系统管理员 |
| `teacher_demo` | `Demo-pass-2026` | 课程教师 |
| `student_demo` | `Demo-pass-2026` | 学生（演示课程成员） |
| `student_other` | `Demo-pass-2026` | 学生（非演示课程成员，用于越权对照） |

`.env` 与 `var/` 不入库；真实密码、模型密钥、课程 PDF 不进入源码。

### Docker Compose

```powershell
Copy-Item .env.example .env
docker compose --env-file .env -f infra/compose.yaml up --build
```

Compose 使用 `pgvector/pgvector:pg17`，`infra/db-init` 以超级用户安装扩展，`migrate` 服务执行 Alembic，API/worker 在其成功后启动，Web 仅绑定 `127.0.0.1:8080`。**本开发机未安装 Docker，未实际启动 Compose**；迁移与测试在本地 PostgreSQL 17 上完成。

## 主要接口

完整 OpenAPI：`docs/openapi.json`（`GET /openapi.json`，生产环境默认关闭）。业务前缀 `/api/v1`，健康检查在根路径：

- 认证：`POST /auth/login`、`POST /auth/logout`、`GET /auth/me`（轮换 CSRF）
- 课程：`GET /courses`、`GET /courses/{id}`、成员增删；管理员账号/课程接口
- 资料：资料登记、版本上传（multipart `file`）、版本列表、页级预览、原 PDF、撤销
- 任务/索引：`GET /jobs/{id}`、失败任务受控重试、创建索引、发布
- 问答：会话创建/列表/删除、`POST /sessions/{id}/messages`（`Idempotency-Key`）、历史、引用详情
- 反馈/审计：本人反馈 upsert、教师课程反馈与处理、课程审计
- 运行信息：`GET /health/live`、`GET /health/ready`、`GET /api/v1/meta`

认证使用 HttpOnly Cookie；写操作要求 `X-CSRF-Token` 与 Origin 校验。非课程成员访问课程资源统一 404；角色不足返回 403；管理员不会因管理员身份自动获得课程内容访问权（成员管理例外，但内容接口仍要求成员资格）。

## 验证与实验结果

以下均为**本机实际执行**的结果，执行日期 2026-10-28，环境为 Windows + 便携 PostgreSQL 17.6（无 pgvector，使用 `float8[]` 精确排序）。

### 自动化测试

```powershell
cd backend
python -m pytest -q
```

- 结果：`75 passed`（单元 + HTTP 集成；测试库 `courseqa_test`，逐用例清理）。
- 覆盖：认证/CSRF/会话撤销、课程对象级权限、PDF 校验、分块边界、BM25/向量/RRF、引用伪造拒绝、refused/failed 分类、幂等、历史软删除、反馈、撤销后引用阻断、索引冲突/回滚、worker 租约与重试、审计脱敏。
- 前端：`npm run test:typecheck` 通过；`npm run build` 产出 `frontend/dist/`。受限沙箱下构建脚本自动切换到未压缩兼容构建（正常环境仍使用标准 Vite），不影响应用代码与接口契约。

### 真实 HTTP 烟雾测试

```powershell
python scripts/smoke_e2e.py
```

结果：登录、课程列表、active 索引、answered（4 条引用，页码 4）、引用详情、反馈、资料列表、管理员边界全部通过；`admin` 的课程列表为空（管理员无课程内容访问权）。

### 离线评测（合成演示集，29 题）

```powershell
python scripts/evaluate.py --run-generation
```

最近一次 `run_id`：`20261030T131046Z-028080bb`（原始输出位于 `var/evaluation/<run_id>/`，不入库）。

| 方案 | Hit@8 | Recall@8 | MRR@8 |
|---|---|---|---|
| BM25 | 1.0000 | 1.0000 | 0.8264 |
| 向量（开发替身哈希） | 1.0000 | 1.0000 | 0.7847 |
| RRF 融合 | 1.0000 | 1.0000 | 0.8125 |

生成运行（本机已接入 DeepSeek，最近 run_id `20261030T131046Z-028080bb`）：24 道可回答问题误拒答 0；5 道不可回答问题正确拒答 5；技术失败 0。生成配置与密钥只在本机 `.env`，不进入仓库。问题集的证据标注为**文档级**（不含精确页号），语料仅 25 个片段，因此 Hit/Recall 饱和，不能外推为真实课程效果；向量为词项哈希替身，不是 bge 语义模型。详见 `docs/评测说明.md`。

### 5 并发轻量负载（本机）

```powershell
python scripts/load_test.py --concurrency 5 --iterations 8
```

结果（40 次普通请求 + 40 次端到端问答，无错误）：普通课程接口 p50 21.6 ms / p95 70.6 ms，问答 p50 76.8 ms / p95 97.5 ms。该结果使用合成语料与替身模型，只证明当前环境下原型远低于 NFR02 目标（1 s / 2 s / 20 s），不代表真实模型或生产规模性能。

### 备份与恢复

```powershell
python scripts/ops_backup.py backup
python scripts/ops_backup.py verify --backup var/backups/<ts>
python scripts/ops_backup.py restore --backup var/backups/<ts> --target-db courseqa_restore --storage-root var/restore-files
```

已实际演练：备份 3 份资料、21 个物理页、25 个片段；恢复到 `courseqa_restore` 后各表行数与备份一致、私有文件 SHA-256 摘要一致。

## 可选 OCR（扫描版 PDF）

默认关闭；启用后仅对没有文本层的物理页做本地 CPU OCR，仍遵守单文件 30 MiB / 300 页限制。

```powershell
cd backend
python -m pip install -e ".[ocr]"
```

在 `.env` 设置：

```env
COURSEQA_OCR_BACKEND=rapidocr
COURSEQA_OCR_MIN_CONFIDENCE=0.5
```

重启 API/worker 后，在系统状态页或 `/api/v1/meta` 查看 `ocr` 状态。整本超限教材需先拆分：

```powershell
python scripts/split_pdf.py --input "C:\path\book.pdf" --pages-per-part 145
```

本机对 434 页、70.5 MB 的《数据库系统概论》第 5 版实测拆为 3 份（145/145/144 页，21.5/21.8/24.1 MiB）。OCR 单页约 9 秒，145 页分册约 20 分钟量级；拆分后引用页码为分册物理页，需在标题/来源记录原书页码范围。完整说明见 [OCR 使用说明](docs/OCR使用说明.md)。

### 回答模式：默认 RAG + 可选原文

默认由 DeepSeek 基于检索到的前 8 条证据片段生成回答；只有用户明确说“原文/书上/教材原话/逐字”时，才走 quote-selector 原文摘录，并校验返回内容必须是证据的精确子串。用户明确说“解释一下/没看懂/简单说明/举个例子”时走通俗解释，但仍只使用证据并生成引用。

```env
COURSEQA_EXTRACTIVE_FIRST_ENABLED=true
COURSEQA_EXTRACTIVE_MAX_SPANS=4
```

### 多轮追问上下文

查询改写只取**上一条成功回答**及其对应问题，压缩为“上一轮问题 + 检索主题 + 最多 5 条要点”，总长度不超过 900 字；拒答和失败消息不进入上下文。这样既能消解“刚才/这个”等指代，又不会让长回答或旧话题污染检索。

相关配置：

```env
COURSEQA_CONVERSATION_CONTEXT_MAX_POINTS=5
COURSEQA_CONVERSATION_CONTEXT_MAX_CHARS=900
```

### 真实 BGE 嵌入（本机已启用）

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install -e ".[embeddings]"
```

将 `BAAI/bge-small-zh-v1.5` 的 ONNX 文件放到 `var/bge_model`，在 `.env` 设置：

```env
COURSEQA_EMBEDDING_BACKEND=fastembed
COURSEQA_EMBEDDING_MODEL=BAAI/bge-small-zh-v1.5
COURSEQA_EMBEDDING_REVISION=bge-small-zh-v1.5
COURSEQA_EMBEDDING_MODEL_PATH=var/bge_model
```

换嵌入模型后必须重建索引；可用 `scripts/reembed_reindex.py` 复制旧片段并重新嵌入，避免重新 OCR。

批量上传时每个文件会创建一份独立资料，适合一次选择 3 个分册；单份资料仍只能有一个版本进入同一索引快照。

## 安全与已知边界

- 支持文本型 PDF；扫描件可在启用可选 OCR 后处理，但复杂表格/公式恢复仍不在范围内；单文件 30 MiB、300 物理页上限。
- 本机演示嵌入已切换为本地 `BAAI/bge-small-zh-v1.5`（fastembed/ONNX，512 维），生成接入 DeepSeek；界面与 `/api/v1/meta` 会明确显示实际后端。仓库默认配置仍保留 hash/fake 以便离线测试。
- 默认 `model_endpoint_mode=local`；外部端点模式下，若证据中存在 `external_processing_allowed=false` 的资料，问答直接阻断并记录审计。
- 登录失败限速、问答限速为**单进程内存**实现；多实例部署需替换为共享存储（已注明）。
- 引用结构校验只证明“摘录存在于本次证据”；可选 claim 级 BGE 相似度校验（默认关闭）提供语义支持下限，但仍不等价于人工事实核查。
- 文档撤销后新检索与旧引用均阻断，历史答案隐藏；活跃索引不会自动重建，需教师后续发布新快照。
- 本机未安装 Docker、pgvector，未执行容器启动与 pgvector 路径的集成测试；迁移与测试覆盖的是 `float8[]` 回退路径。

## 目录

```text
backend/src/courseqa/      API、认证、课程、资料、导入、索引、检索、问答、反馈、审计
backend/migrations/        Alembic 初始迁移
backend/tests/             单元与 HTTP 集成测试
frontend/src/              Vue 页面、组件、API 客户端与内存 CSRF 状态
scripts/                   本地数据库、演示语料、评测、备份恢复、OpenAPI、烟雾测试
docs/                      规格、实现说明、需求追踪、测试报告、部署运维、用户手册、评测说明
infra/                     Docker Compose 与扩展初始化
```

## 文档索引

- [工程规格](docs/superpowers/specs/2026-10-27-courseqa-engineering-spec.md)
- [架构与实现说明](docs/架构与实现.md)
- [需求追踪矩阵](docs/需求追踪矩阵.md)
- [测试报告](docs/测试报告.md)
- [浏览器验收记录](docs/浏览器验收记录.md)
- [OCR 使用说明](docs/OCR使用说明.md)
- [大模型接入说明](docs/大模型接入.md)
- [评测说明](docs/评测说明.md)
- [实验设计](docs/实验设计.md)
- [部署与运维手册](docs/部署运维.md)
- [用户使用手册](docs/用户手册.md)
- [已知限制](docs/已知限制.md)
- [OpenAPI](docs/openapi.json)

## 明确不做与待部署者提供

不做开放注册、自动阅卷、跨课程检索/推理、自动联网搜索、模型训练、未经授权的外部 OCR 服务。部署者需提供：合法授权的课程 PDF 及外发许可、真实模型端点与预算/访问许可、实际部署硬件与秘密注入方式、学校要求的表格/签字与论文模板。缺失这些信息不影响合成语料下的功能演示，但阻塞真实语料评测、真实模型调用与正式论文结论。
