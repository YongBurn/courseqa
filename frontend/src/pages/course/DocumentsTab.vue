<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { apiFetch } from '../../api/client'
import type {
  BatchUploadResponse,
  Course,
  CourseMemberRole,
  CreateDocumentResponse,
  DocumentItem,
  DocumentListResponse,
  DocumentVersion,
  DocumentVersionListResponse,
  RevokeDocumentResponse,
  UploadVersionResponse,
  VersionWithJob,
} from '../../api/types'
import EmptyState from '../../components/EmptyState.vue'
import ErrorNotice from '../../components/ErrorNotice.vue'
import LoadingBlock from '../../components/LoadingBlock.vue'
import ModalDialog from '../../components/ModalDialog.vue'
import PollingJob from '../../components/PollingJob.vue'
import StatusBadge from '../../components/StatusBadge.vue'
import ConfirmDialog from '../../components/ConfirmDialog.vue'
import VersionPreviewDialog from '../../components/VersionPreviewDialog.vue'
import { messageOf, requestIdOf } from '../../utils/errors'
import { formatBytes, formatDateTime } from '../../utils/format'
import {
  documentStatusMeta,
  jobStatusMeta,
  versionStatusMeta,
} from '../../utils/labels'

const props = defineProps<{
  course: Course
  role: CourseMemberRole
}>()

const isTeacher = computed(() => props.role === 'teacher')

const documents = ref<DocumentItem[]>([])
const activeIndexId = ref<string | null>(null)
const loading = ref(true)
const error = ref<unknown>(null)
const pageNotice = ref('')

const createOpen = ref(false)
const creating = ref(false)
const createError = ref<unknown>(null)
const createForm = reactive({
  title: '',
  source: '',
  authorization_basis: '',
  external_processing_allowed: false,
})

const uploadTarget = ref<DocumentItem | null>(null)
const uploadFile = ref<File | null>(null)
const uploadInput = ref<HTMLInputElement | null>(null)
const uploading = ref(false)
const uploadError = ref<unknown>(null)
const uploadResult = ref<UploadVersionResponse | null>(null)

const batchOpen = ref(false)
const batchFiles = ref<File[]>([])
const batchInput = ref<HTMLInputElement | null>(null)
const batchSubmitting = ref(false)
const batchError = ref<unknown>(null)
const batchResult = ref<BatchUploadResponse | null>(null)
const batchForm = reactive({
  title_prefix: '',
  source: '',
  authorization_basis: '',
  external_processing_allowed: false,
})

const expandedDocs = reactive<Record<string, boolean>>({})
const versionsState = reactive<
  Record<string, { loading: boolean; error: unknown; items: VersionWithJob[] | null }>
>({})

const previewVersionId = ref<string | null>(null)

const revokeTarget = ref<DocumentItem | null>(null)
const revoking = ref(false)
const revokeError = ref<unknown>(null)

function pdfHref(versionId: string, page = 1): string {
  return `/api/v1/versions/${versionId}/file#page=${page}`
}

async function loadDocuments(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const response = await apiFetch<DocumentListResponse>(
      `/courses/${props.course.id}/documents`,
    )
    documents.value = response.items
    activeIndexId.value = response.active_index_id
  } catch (caught) {
    error.value = caught
  } finally {
    loading.value = false
  }
}

function openCreate(): void {
  createError.value = null
  createForm.title = ''
  createForm.source = ''
  createForm.authorization_basis = ''
  createForm.external_processing_allowed = false
  createOpen.value = true
}

async function submitCreate(): Promise<void> {
  if (creating.value) return
  const title = createForm.title.trim()
  const source = createForm.source.trim()
  const basis = createForm.authorization_basis.trim()
  if (!title || !source || !basis) {
    createError.value = new Error('请填写资料标题、来源与授权依据。')
    return
  }
  creating.value = true
  createError.value = null
  try {
    await apiFetch<CreateDocumentResponse>(`/courses/${props.course.id}/documents`, {
      method: 'POST',
      body: {
        title,
        source,
        authorization_basis: basis,
        external_processing_allowed: createForm.external_processing_allowed,
      },
    })
    createOpen.value = false
    pageNotice.value = '资料已登记。请继续上传 PDF 版本，解析完成后可加入索引。'
    await loadDocuments()
  } catch (caught) {
    createError.value = caught
  } finally {
    creating.value = false
  }
}

function openUpload(document: DocumentItem): void {
  uploadTarget.value = document
  uploadFile.value = null
  uploadError.value = null
  uploadResult.value = null
  if (uploadInput.value) uploadInput.value.value = ''
}

function closeUpload(): void {
  if (uploading.value) return
  uploadTarget.value = null
  uploadFile.value = null
  uploadError.value = null
  uploadResult.value = null
}

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  uploadFile.value = input.files?.[0] ?? null
  uploadError.value = null
}

function invalidateVersions(documentId: string): void {
  delete versionsState[documentId]
  if (expandedDocs[documentId]) void loadVersions(documentId)
}

async function submitUpload(): Promise<void> {
  const document = uploadTarget.value
  const file = uploadFile.value
  if (!document) return
  if (!file) {
    uploadError.value = new Error('请选择一个 PDF 文件。')
    return
  }
  uploading.value = true
  uploadError.value = null
  uploadResult.value = null
  try {
    const formData = new FormData()
    formData.append('file', file)
    const result = await apiFetch<UploadVersionResponse>(
      `/documents/${document.document_id}/versions`,
      { method: 'POST', rawBody: formData },
    )
    uploadResult.value = result
    uploadFile.value = null
    if (uploadInput.value) uploadInput.value.value = ''
    pageNotice.value = result.duplicate
      ? '检测到相同内容的 PDF，已复用已有版本与导入任务。'
      : '文件已上传，正在后台解析。可在此查看任务进度。'
    invalidateVersions(document.document_id)
    await loadDocuments()
  } catch (caught) {
    uploadError.value = caught
  } finally {
    uploading.value = false
  }
}

function openBatch(): void {
  batchError.value = null
  batchResult.value = null
  batchFiles.value = []
  batchForm.title_prefix = ''
  batchForm.source = ''
  batchForm.authorization_basis = ''
  batchForm.external_processing_allowed = false
  if (batchInput.value) batchInput.value.value = ''
  batchOpen.value = true
}

function closeBatch(): void {
  if (batchSubmitting.value) return
  batchOpen.value = false
}

function onBatchFiles(event: Event): void {
  const input = event.target as HTMLInputElement
  batchFiles.value = Array.from(input.files ?? [])
  batchError.value = null
}

function removeBatchFile(index: number): void {
  batchFiles.value.splice(index, 1)
}

async function submitBatch(): Promise<void> {
  if (batchSubmitting.value) return
  if (!batchFiles.value.length) {
    batchError.value = new Error('请选择至少一个 PDF 文件。')
    return
  }
  if (!batchForm.source.trim() || !batchForm.authorization_basis.trim()) {
    batchError.value = new Error('请填写资料来源与授权依据。')
    return
  }
  batchSubmitting.value = true
  batchError.value = null
  batchResult.value = null
  try {
    const formData = new FormData()
    for (const file of batchFiles.value) formData.append('files', file)
    formData.append('title_prefix', batchForm.title_prefix.trim())
    formData.append('source', batchForm.source.trim())
    formData.append('authorization_basis', batchForm.authorization_basis.trim())
    formData.append(
      'external_processing_allowed',
      batchForm.external_processing_allowed ? 'true' : 'false',
    )
    const result = await apiFetch<BatchUploadResponse>(
      `/courses/${props.course.id}/documents/batch`,
      { method: 'POST', rawBody: formData },
    )
    batchResult.value = result
    batchFiles.value = []
    if (batchInput.value) batchInput.value.value = ''
    pageNotice.value = `批量上传：已受理 ${result.accepted} 个，失败 ${result.failed} 个。`
    await loadDocuments()
  } catch (caught) {
    batchError.value = caught
  } finally {
    batchSubmitting.value = false
  }
}

async function loadVersions(documentId: string): Promise<void> {
  const previous = versionsState[documentId]
  versionsState[documentId] = {
    loading: true,
    error: null,
    items: previous?.items ?? null,
  }
  try {
    const response = await apiFetch<DocumentVersionListResponse>(
      `/documents/${documentId}/versions`,
    )
    versionsState[documentId] = {
      loading: false,
      error: null,
      items: response.items,
    }
  } catch (caught) {
    versionsState[documentId] = {
      loading: false,
      error: caught,
      items: previous?.items ?? null,
    }
  }
}

function toggleVersions(document: DocumentItem): void {
  const id = document.document_id
  expandedDocs[id] = !expandedDocs[id]
  if (expandedDocs[id] && !versionsState[id]?.items) {
    void loadVersions(id)
  }
}

function versionsFor(documentId: string) {
  return versionsState[documentId] ?? null
}

function openPreview(version: DocumentVersion | VersionWithJob): void {
  previewVersionId.value = version.version_id
}

function requestRevoke(document: DocumentItem): void {
  revokeTarget.value = document
  revokeError.value = null
}

async function confirmRevoke(): Promise<void> {
  const document = revokeTarget.value
  if (!document || revoking.value) return
  revoking.value = true
  revokeError.value = null
  try {
    const result = await apiFetch<RevokeDocumentResponse>(
      `/documents/${document.document_id}/revoke`,
      { method: 'POST' },
    )
    revokeTarget.value = null
    pageNotice.value = `资料已撤销，共影响 ${result.affected_versions} 个版本。学生将无法再访问该资料。`
    invalidateVersions(document.document_id)
    await loadDocuments()
  } catch (caught) {
    revokeError.value = caught
  } finally {
    revoking.value = false
  }
}

function handleJobTerminal(): void {
  void loadDocuments()
}

function handleUploadJobTerminal(): void {
  const document = uploadTarget.value
  if (document) invalidateVersions(document.document_id)
  void loadDocuments()
}

onMounted(() => {
  void loadDocuments()
})
</script>

<template>
  <div class="documents-tab">
    <div class="tab-heading">
      <div>
        <h2>课程资料</h2>
        <p class="description">
          {{
            isTeacher
              ? '登记资料、上传 PDF 版本并查看解析结果。解析就绪的版本才能加入索引。'
              : '学生只能查看已发布索引中的资料版本；未发布或已撤销的资料不会显示。'
          }}
        </p>
      </div>
      <div v-if="isTeacher" class="tab-actions">
        <button class="btn btn-secondary" type="button" @click="openBatch">
          批量上传
        </button>
        <button class="btn btn-primary" type="button" @click="openCreate">
          登记资料
        </button>
      </div>
    </div>

    <p class="notice notice-info">
      <strong>合成演示语料提示：</strong>
      演示课程中的 PDF 与问答可能来自合成演示语料，仅用于功能与流程演示，不代表真实课程资料或真实模型效果。
    </p>

    <p v-if="pageNotice" class="notice notice-success" role="status">{{ pageNotice }}</p>

    <LoadingBlock v-if="loading" message="正在加载课程资料…" />

    <ErrorNotice
      v-else-if="error"
      :message="messageOf(error)"
      :request-id="requestIdOf(error)"
      @retry="loadDocuments"
    />

    <template v-else>
      <div v-if="documents.length" class="list-summary">
        <span>共 {{ documents.length }} 份资料</span>
        <span v-if="activeIndexId" class="muted">
          当前活跃索引 <code>{{ activeIndexId.slice(0, 8) }}</code>
        </span>
        <span v-else class="muted">课程尚未发布索引</span>
      </div>

      <ul v-if="documents.length" class="doc-list">
        <li v-for="document in documents" :key="document.document_id" class="doc-card card">
          <div class="doc-card-head">
            <div>
              <h3>{{ document.title }}</h3>
              <p class="doc-source">来源：{{ document.source }}</p>
            </div>
            <StatusBadge
              :label="documentStatusMeta(document.status).label"
              :tone="documentStatusMeta(document.status).tone"
            />
          </div>

          <dl class="meta-grid">
            <div>
              <dt>登记时间</dt>
              <dd>{{ formatDateTime(document.created_at) }}</dd>
            </div>
            <div>
              <dt>外部处理</dt>
              <dd>
                {{
                  document.external_processing_allowed
                    ? '允许发送到外部模型端点'
                    : '仅限本地 / 校园端点'
                }}
              </dd>
            </div>
            <div v-if="isTeacher && document.authorization_basis">
              <dt>授权依据</dt>
              <dd>{{ document.authorization_basis }}</dd>
            </div>
            <div v-if="document.revoked_at">
              <dt>撤销时间</dt>
              <dd>{{ formatDateTime(document.revoked_at) }}</dd>
            </div>
          </dl>

          <div v-if="document.version" class="version-summary">
            <div class="version-line">
              <StatusBadge
                :label="versionStatusMeta(document.version.status).label"
                :tone="versionStatusMeta(document.version.status).tone"
              />
              <span class="version-title">
                第 {{ document.version.version_no }} 版 ·
                {{ document.version.original_filename }}
              </span>
            </div>
            <p class="field-hint">
              {{ document.version.page_count ?? '—' }} 页 ·
              {{ document.version.chunk_count ?? '—' }} 个文本片段 ·
              上传于 {{ formatDateTime(document.version.created_at) }}
              （{{ formatBytes(document.version.byte_size) }}）
            </p>
            <p v-if="document.version.error_code" class="text-danger">
              解析错误码：<code>{{ document.version.error_code }}</code>
            </p>
          </div>
          <p v-else class="field-hint">尚未上传 PDF 版本。</p>

          <div v-if="document.job" class="doc-job">
            <PollingJob
              :job-id="document.job.job_id"
              :initial-job="document.job"
              compact
              @terminal="handleJobTerminal"
            />
          </div>

          <div class="doc-actions">
            <a
              v-if="document.version && document.status === 'active'"
              class="btn btn-secondary btn-sm"
              :href="pdfHref(document.version.version_id)"
              target="_blank"
              rel="noopener noreferrer"
            >
              打开 PDF
            </a>
            <button
              v-if="isTeacher && document.status === 'active'"
              class="btn btn-secondary btn-sm"
              type="button"
              @click="openUpload(document)"
            >
              {{ document.version ? '上传新版本' : '上传 PDF 版本' }}
            </button>
            <button
              v-if="isTeacher && document.version && document.status === 'active'"
              class="btn btn-secondary btn-sm"
              type="button"
              @click="openPreview(document.version)"
            >
              页级预览
            </button>
            <button
              v-if="isTeacher"
              class="btn btn-ghost btn-sm"
              type="button"
              @click="toggleVersions(document)"
            >
              {{ expandedDocs[document.document_id] ? '收起版本列表' : '版本列表' }}
            </button>
            <button
              v-if="isTeacher && document.status === 'active'"
              class="btn btn-danger btn-sm"
              type="button"
              @click="requestRevoke(document)"
            >
              撤销资料
            </button>
          </div>
          <p v-if="document.status === 'revoked'" class="field-hint">
            该资料已撤销：不能上传新版本、预览或打开原文件；如需重新导入，请点击“登记资料”创建新资料。
          </p>

          <div v-if="isTeacher && expandedDocs[document.document_id]" class="version-panel">
            <LoadingBlock
              v-if="versionsFor(document.document_id)?.loading"
              message="正在加载版本列表…"
              compact
            />
            <ErrorNotice
              v-else-if="versionsFor(document.document_id)?.error"
              :message="messageOf(versionsFor(document.document_id)?.error)"
              :request-id="requestIdOf(versionsFor(document.document_id)?.error)"
              @retry="loadVersions(document.document_id)"
            />
            <EmptyState
              v-else-if="!versionsFor(document.document_id)?.items?.length"
              title="暂无版本记录"
              description="上传 PDF 后，版本与解析状态会显示在这里。"
            />
            <div v-else class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr>
                    <th scope="col">版本</th>
                    <th scope="col">文件</th>
                    <th scope="col">页数 / 片段</th>
                    <th scope="col">状态</th>
                    <th scope="col">上传时间</th>
                    <th scope="col">操作</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="version in versionsFor(document.document_id)?.items ?? []"
                    :key="version.version_id"
                  >
                    <td>第 {{ version.version_no }} 版</td>
                    <td class="cell-wrap">
                      {{ version.original_filename }}
                      <span class="field-hint">{{ formatBytes(version.byte_size) }}</span>
                    </td>
                    <td>
                      {{ version.page_count ?? '—' }} /
                      {{ version.chunk_count ?? '—' }}
                    </td>
                    <td>
                      <StatusBadge
                        :label="versionStatusMeta(version.status).label"
                        :tone="versionStatusMeta(version.status).tone"
                      />
                      <p v-if="version.error_code" class="field-hint">
                        错误码 <code>{{ version.error_code }}</code>
                      </p>
                      <p v-if="version.job" class="field-hint">
                        导入任务：{{ jobStatusMeta(version.job.status).label }}
                      </p>
                    </td>
                    <td>{{ formatDateTime(version.created_at) }}</td>
                    <td class="table-actions">
                      <button
                        class="btn btn-ghost btn-sm"
                        type="button"
                        @click="openPreview(version)"
                      >
                        预览
                      </button>
                      <a
                        class="btn btn-ghost btn-sm"
                        :href="pdfHref(version.version_id)"
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        PDF
                      </a>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </li>
      </ul>

      <EmptyState
        v-else
        :title="isTeacher ? '还没有登记资料' : '暂无可查看的资料'"
        :description="
          isTeacher
            ? '先登记资料元数据，再上传 PDF 版本；解析完成并构建索引后学生才能提问。'
            : '教师尚未发布可查看的资料版本。请等待教师上传资料并发布索引。'
        "
      >
        <button v-if="isTeacher" class="btn btn-primary" type="button" @click="openCreate">
          登记第一份资料
        </button>
      </EmptyState>
    </template>

    <ModalDialog
      :open="createOpen"
      title="登记资料"
      size="md"
      :dismissible="!creating"
      @close="createOpen = false"
    >
      <form class="form-grid" @submit.prevent="submitCreate">
        <div class="field">
          <label class="field-label" for="doc-title">资料标题</label>
          <input
            id="doc-title"
            v-model="createForm.title"
            class="input"
            type="text"
            maxlength="256"
            required
            placeholder="例如：数据库原理讲义 · 关系范式"
          />
        </div>
        <div class="field">
          <label class="field-label" for="doc-source">资料来源</label>
          <input
            id="doc-source"
            v-model="createForm.source"
            class="input"
            type="text"
            maxlength="256"
            required
            placeholder="例如：课程自编讲义 / 公开教学材料"
          />
        </div>
        <div class="field">
          <label class="field-label" for="doc-basis">授权依据</label>
          <input
            id="doc-basis"
            v-model="createForm.authorization_basis"
            class="input"
            type="text"
            maxlength="256"
            required
            placeholder="说明资料用于课程问答的授权依据"
          />
          <p class="field-hint">该字段仅教师可见，用于记录资料使用授权。</p>
        </div>
        <label class="checkbox-field" for="doc-external">
          <input
            id="doc-external"
            v-model="createForm.external_processing_allowed"
            type="checkbox"
          />
          <span>允许该资料证据发送到外部模型端点</span>
        </label>

        <ErrorNotice
          v-if="createError"
          :message="messageOf(createError)"
          :request-id="requestIdOf(createError)"
          :retryable="false"
        />

        <div class="form-actions">
          <button
            class="btn btn-secondary"
            type="button"
            :disabled="creating"
            @click="createOpen = false"
          >
            取消
          </button>
          <button class="btn btn-primary" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '登记资料' }}
          </button>
        </div>
      </form>
    </ModalDialog>

    <ModalDialog
      :open="uploadTarget !== null"
      :title="uploadTarget ? `上传 PDF 版本 · ${uploadTarget.title}` : '上传 PDF 版本'"
      size="md"
      :dismissible="!uploading"
      @close="closeUpload"
    >
      <div v-if="uploadTarget" class="upload-body">
        <p class="field-hint">
          仅支持可解析文字的 PDF；服务端会校验文件类型、大小与页数。扫描件可能因无可提取文字而失败。
        </p>

        <div class="field">
          <label class="field-label" for="upload-file">选择 PDF 文件</label>
          <input
            id="upload-file"
            ref="uploadInput"
            class="input"
            type="file"
            accept="application/pdf,.pdf"
            :disabled="uploading"
            @change="onFileChange"
          />
        </div>

        <ErrorNotice
          v-if="uploadError"
          :message="messageOf(uploadError)"
          :request-id="requestIdOf(uploadError)"
          :retryable="false"
        />

        <div v-if="uploadResult" class="upload-result">
          <p class="notice notice-success">
            {{
              uploadResult.duplicate
                ? '该文件与已有版本内容相同，已复用已有版本与导入任务。'
                : '上传成功，已创建后台解析任务。'
            }}
          </p>
          <dl class="meta-grid">
            <div>
              <dt>版本</dt>
              <dd>第 {{ uploadResult.version.version_no }} 版</dd>
            </div>
            <div>
              <dt>文件</dt>
              <dd>{{ uploadResult.version.original_filename }}</dd>
            </div>
            <div>
              <dt>页数</dt>
              <dd>{{ uploadResult.version.page_count ?? '—' }}</dd>
            </div>
          </dl>
          <PollingJob
            v-if="uploadResult.job"
            :job-id="uploadResult.job.job_id"
            :initial-job="uploadResult.job"
            @terminal="handleUploadJobTerminal"
          />
          <p v-else class="field-hint">服务端未返回导入任务信息，请稍后刷新版本列表查看状态。</p>
        </div>

        <div class="form-actions">
          <button
            class="btn btn-secondary"
            type="button"
            :disabled="uploading"
            @click="closeUpload"
          >
            关闭
          </button>
          <button
            v-if="!uploadResult"
            class="btn btn-primary"
            type="button"
            :disabled="uploading || !uploadFile"
            @click="submitUpload"
          >
            {{ uploading ? '上传中…' : '上传并解析' }}
          </button>
        </div>
      </div>
    </ModalDialog>

    <ModalDialog
      :open="batchOpen"
      title="批量上传 PDF（每份文件创建一份独立资料）"
      size="lg"
      :dismissible="!batchSubmitting"
      @close="closeBatch"
    >
      <form class="form-grid" @submit.prevent="submitBatch">
        <p class="field-hint">
          一次可选择多个 PDF；每个文件会创建一份独立资料并各自创建解析任务。
          单文件仍需 ≤30 MiB、≤300 页；扫描页需要 OCR 已启用。OCR 处理可能需要数十分钟。
        </p>
        <div class="field">
          <label class="field-label" for="batch-title-prefix">标题前缀（可选）</label>
          <input
            id="batch-title-prefix"
            v-model="batchForm.title_prefix"
            class="input"
            type="text"
            maxlength="120"
            placeholder="例如：数据库系统概论 第5版"
          />
          <p class="field-hint">最终标题为“前缀 + 文件名”，便于区分各分册。</p>
        </div>
        <div class="field">
          <label class="field-label" for="batch-source">资料来源</label>
          <input
            id="batch-source"
            v-model="batchForm.source"
            class="input"
            type="text"
            maxlength="256"
            required
            placeholder="例如：课程自编讲义 / 授权教材"
          />
        </div>
        <div class="field">
          <label class="field-label" for="batch-basis">授权依据</label>
          <input
            id="batch-basis"
            v-model="batchForm.authorization_basis"
            class="input"
            type="text"
            maxlength="256"
            required
            placeholder="说明资料用于课程问答的授权依据"
          />
        </div>
        <label class="checkbox-field" for="batch-external">
          <input
            id="batch-external"
            v-model="batchForm.external_processing_allowed"
            type="checkbox"
          />
          <span>允许这些资料证据发送到外部模型端点</span>
        </label>
        <div class="field">
          <label class="field-label" for="batch-files">选择 PDF 文件（可多选）</label>
          <input
            id="batch-files"
            ref="batchInput"
            class="input"
            type="file"
            accept="application/pdf,.pdf"
            multiple
            :disabled="batchSubmitting"
            @change="onBatchFiles"
          />
        </div>

        <ul v-if="batchFiles.length" class="batch-file-list">
          <li v-for="(file, index) in batchFiles" :key="`${file.name}-${index}`">
            <span>{{ file.name }}</span>
            <span class="muted">{{ formatBytes(file.size) }}</span>
            <button
              class="btn btn-ghost btn-small"
              type="button"
              :disabled="batchSubmitting"
              @click="removeBatchFile(index)"
            >
              移除
            </button>
          </li>
        </ul>

        <ErrorNotice
          v-if="batchError"
          :message="messageOf(batchError)"
          :request-id="requestIdOf(batchError)"
          :retryable="false"
        />

        <div v-if="batchResult" class="batch-result">
          <p class="notice" :class="batchResult.failed ? 'notice-warning' : 'notice-success'">
            已受理 {{ batchResult.accepted }} 个，失败 {{ batchResult.failed }} 个。
            任务在后台执行，可关闭弹窗后继续查看资料列表。
          </p>
          <ul class="batch-result-list">
            <li v-for="item in batchResult.items" :key="item.file">
              <div class="batch-result-head">
                <strong>{{ item.file }}</strong>
                <StatusBadge
                  :label="item.status === 'accepted' ? '已受理' : '失败'"
                  :tone="item.status === 'accepted' ? 'success' : 'danger'"
                />
              </div>
              <p v-if="item.status === 'rejected'" class="field-hint">
                {{ item.error?.code }}：{{ item.error?.message }}
              </p>
              <template v-else>
                <p class="field-hint">
                  {{ item.document?.title }} · 第 {{ item.version?.version_no }} 版
                </p>
                <PollingJob
                  v-if="item.job"
                  :job-id="item.job.job_id"
                  :initial-job="item.job"
                  compact
                  @terminal="loadDocuments"
                />
              </template>
            </li>
          </ul>
        </div>

        <div class="form-actions">
          <button
            class="btn btn-secondary"
            type="button"
            :disabled="batchSubmitting"
            @click="closeBatch"
          >
            关闭
          </button>
          <button
            class="btn btn-primary"
            type="submit"
            :disabled="batchSubmitting || !batchFiles.length"
          >
            {{ batchSubmitting ? '上传中…' : '批量上传并解析' }}
          </button>
        </div>
      </form>
    </ModalDialog>

    <ConfirmDialog
      :open="revokeTarget !== null"
      title="撤销资料"
      :message="
        revokeTarget
          ? `确定撤销“${revokeTarget.title}”吗？撤销后学生将立即无法访问该资料及其版本，相关版本也不能再用于索引构建。此操作不可撤销。`
          : ''
      "
      confirm-label="确认撤销"
      :busy="revoking"
      @cancel="revokeTarget = null"
      @confirm="confirmRevoke"
    >
      <ErrorNotice
        v-if="revokeError"
        :message="messageOf(revokeError)"
        :request-id="requestIdOf(revokeError)"
        :retryable="false"
      />
    </ConfirmDialog>

    <VersionPreviewDialog
      :open="previewVersionId !== null"
      :version-id="previewVersionId"
      @close="previewVersionId = null"
    />
  </div>
</template>
