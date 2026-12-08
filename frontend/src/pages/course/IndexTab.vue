<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ApiError, apiFetch } from '../../api/client'
import type {
  Course,
  DocumentListResponse,
  DocumentVersion,
  IndexBuild,
  IndexCreateResponse,
  IndexDetailResponse,
  IndexListResponse,
  Job,
} from '../../api/types'
import EmptyState from '../../components/EmptyState.vue'
import ErrorNotice from '../../components/ErrorNotice.vue'
import LoadingBlock from '../../components/LoadingBlock.vue'
import StatusBadge from '../../components/StatusBadge.vue'
import { messageOf, requestIdOf } from '../../utils/errors'
import { formatDateTime, shortId } from '../../utils/format'
import {
  indexStatusMeta,
  jobStatusMeta,
  jobTypeLabel,
  versionStatusMeta,
} from '../../utils/labels'

interface ReadyVersion {
  documentId: string
  title: string
  version: DocumentVersion
}

const props = defineProps<{ course: Course }>()
const emit = defineEmits<{ 'course-updated': [] }>()

const loading = ref(true)
const error = ref<unknown>(null)

const readyVersions = ref<ReadyVersion[]>([])
const activeIndexId = ref<string | null>(null)
const selectedIds = ref<string[]>([])

const creating = ref(false)
const createError = ref<unknown>(null)
const createNotice = ref('')

const currentIndex = ref<IndexBuild | null>(null)
const currentJob = ref<Job | null>(null)
const indexPolling = ref(false)
const indexError = ref<unknown>(null)

const publishing = ref(false)
const publishError = ref<unknown>(null)
const publishNotice = ref('')

const recentIndexes = ref<IndexBuild[]>([])
const indexesLoading = ref(false)
const indexesError = ref<unknown>(null)

const jobs = ref<Job[]>([])
const jobsLoading = ref(false)
const jobsError = ref<unknown>(null)

let indexTimer: ReturnType<typeof setTimeout> | null = null
let jobsTimer: ReturnType<typeof setTimeout> | null = null
let activePollingId = ''
let disposed = false

const allSelected = computed(
  () =>
    readyVersions.value.length > 0 &&
    selectedIds.value.length === readyVersions.value.length,
)

const currentIndexMeta = computed(() =>
  currentIndex.value ? indexStatusMeta(currentIndex.value.status) : null,
)

const publishConflict = computed(
  () => publishError.value instanceof ApiError && publishError.value.code === 'INDEX_CONFLICT',
)

function clearIndexTimer(): void {
  if (indexTimer !== null) {
    clearTimeout(indexTimer)
    indexTimer = null
  }
}

function clearJobsTimer(): void {
  if (jobsTimer !== null) {
    clearTimeout(jobsTimer)
    jobsTimer = null
  }
}

async function loadWorkspace(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const response = await apiFetch<DocumentListResponse>(
      `/courses/${props.course.id}/documents`,
    )
    const versions: ReadyVersion[] = []
    for (const document of response.items) {
      if (
        document.status === 'active' &&
        document.version &&
        document.version.status === 'ready'
      ) {
        versions.push({
          documentId: document.document_id,
          title: document.title,
          version: document.version,
        })
      }
    }
    readyVersions.value = versions
    activeIndexId.value = response.active_index_id
    const available = new Set(versions.map((item) => item.version.version_id))
    selectedIds.value = selectedIds.value.filter((id) => available.has(id))
  } catch (caught) {
    error.value = caught
  } finally {
    loading.value = false
  }
}

async function loadIndexes(): Promise<void> {
  indexesLoading.value = true
  indexesError.value = null
  try {
    const response = await apiFetch<IndexListResponse>(
      `/courses/${props.course.id}/indexes`,
    )
    recentIndexes.value = response.items.slice(0, 8)
  } catch (caught) {
    indexesError.value = caught
  } finally {
    indexesLoading.value = false
  }
}

async function loadJobs(): Promise<void> {
  clearJobsTimer()
  jobsLoading.value = true
  jobsError.value = null
  try {
    const response = await apiFetch<{ items: Job[] }>(`/courses/${props.course.id}/jobs`)
    jobs.value = response.items
    scheduleJobsRefresh()
  } catch (caught) {
    jobsError.value = caught
  } finally {
    jobsLoading.value = false
  }
}

function scheduleJobsRefresh(): void {
  clearJobsTimer()
  if (disposed) return
  if (jobs.value.some((job) => job.status === 'queued' || job.status === 'running')) {
    jobsTimer = setTimeout(() => {
      void loadJobs()
    }, 3000)
  }
}

async function pollIndex(indexId: string): Promise<void> {
  if (activePollingId !== indexId) return
  clearIndexTimer()
  try {
    const response = await apiFetch<IndexDetailResponse>(`/indexes/${indexId}`)
    if (activePollingId !== indexId) return
    currentIndex.value = response.index
    indexError.value = null
    if (['ready', 'failed', 'published', 'superseded'].includes(response.index.status)) {
      indexPolling.value = false
      clearIndexTimer()
      void loadJobs()
      void loadIndexes()
      return
    }
    indexTimer = setTimeout(() => {
      void pollIndex(indexId)
    }, 1500)
  } catch (caught) {
    if (activePollingId !== indexId) return
    indexError.value = caught
    indexPolling.value = false
    clearIndexTimer()
  }
}

function startIndexPolling(indexId: string): void {
  clearIndexTimer()
  activePollingId = indexId
  indexPolling.value = true
  indexError.value = null
  indexTimer = setTimeout(() => {
    void pollIndex(indexId)
  }, 1200)
}

function resumeIndexPolling(): void {
  const index = currentIndex.value
  if (!index) return
  startIndexPolling(index.index_id)
  void pollIndex(index.index_id)
}

async function createIndex(): Promise<void> {
  if (creating.value) return
  if (selectedIds.value.length === 0) {
    createError.value = new Error('请至少选择一个已就绪的资料版本。')
    return
  }
  creating.value = true
  createError.value = null
  createNotice.value = ''
  publishNotice.value = ''
  publishError.value = null
  indexError.value = null
  currentIndex.value = null
  currentJob.value = null
  try {
    const response = await apiFetch<IndexCreateResponse>(
      `/courses/${props.course.id}/indexes`,
      {
        method: 'POST',
        body: {
          version_ids: selectedIds.value,
          expected_active_index_id: activeIndexId.value,
        },
      },
    )
    currentIndex.value = response.index
    currentJob.value = response.job
    createNotice.value = '索引构建任务已提交，正在轮询构建状态。'
    startIndexPolling(response.index.index_id)
    void loadJobs()
    void loadIndexes()
  } catch (caught) {
    createError.value = caught
  } finally {
    creating.value = false
  }
}

async function publishIndex(): Promise<void> {
  const index = currentIndex.value
  if (!index || publishing.value) return
  publishing.value = true
  publishError.value = null
  publishNotice.value = ''
  try {
    const fresh = await apiFetch<{ course: Course }>(`/courses/${props.course.id}`)
    activeIndexId.value = fresh.course.active_index_id
    const response = await apiFetch<IndexDetailResponse>(
      `/indexes/${index.index_id}/publish`,
      {
        method: 'POST',
        body: { expected_active_index_id: activeIndexId.value },
      },
    )
    currentIndex.value = response.index
    activeIndexId.value = response.index.index_id
    publishNotice.value = '索引已发布。学生现在可以基于该索引中的资料提问。'
    emit('course-updated')
    void loadIndexes()
    void loadJobs()
  } catch (caught) {
    publishError.value = caught
  } finally {
    publishing.value = false
  }
}

async function refreshWorkspace(): Promise<void> {
  publishError.value = null
  await loadWorkspace()
  await loadIndexes()
  await loadJobs()
}

async function retryPublish(): Promise<void> {
  if (publishConflict.value) {
    await refreshWorkspace()
    return
  }
  await publishIndex()
}

function toggleAll(): void {
  if (allSelected.value) {
    selectedIds.value = []
  } else {
    selectedIds.value = readyVersions.value.map((item) => item.version.version_id)
  }
}

onMounted(() => {
  void loadWorkspace()
  void loadIndexes()
  void loadJobs()
})

onBeforeUnmount(() => {
  disposed = true
  activePollingId = ''
  clearIndexTimer()
  clearJobsTimer()
})
</script>

<template>
  <div class="index-tab">
    <div class="tab-heading">
      <div>
        <h2>索引与任务</h2>
        <p class="description">
          从已就绪的资料版本构建检索快照，构建完成后原子发布为课程活跃索引。发布后学生才能提问。
        </p>
      </div>
      <button class="btn btn-secondary" type="button" @click="refreshWorkspace">
        刷新课程状态
      </button>
    </div>

    <p class="notice notice-info">
      当前活跃索引：
      <template v-if="activeIndexId">
        <code>{{ shortId(activeIndexId, 12) }}</code>
      </template>
      <template v-else>尚未发布索引</template>
      。发布操作会带上 expected_active_index_id，若活跃索引已被其他操作更新，系统会提示刷新。
    </p>

    <p class="notice notice-warning">
      任务由独立 worker 进程异步处理；若任务长时间停留在“排队中”，请确认后台 worker 已启动。
    </p>

    <LoadingBlock v-if="loading" message="正在加载可索引版本…" />

    <ErrorNotice
      v-else-if="error"
      :message="messageOf(error)"
      :request-id="requestIdOf(error)"
      @retry="loadWorkspace"
    />

    <template v-else>
      <section class="card index-section" aria-labelledby="index-versions-title">
        <div class="section-heading-row">
          <div>
            <h3 id="index-versions-title">选择版本</h3>
            <p class="field-hint">只有状态为“已就绪”的版本可以加入索引；同一资料只能选择一个版本。</p>
          </div>
          <button
            v-if="readyVersions.length"
            class="btn btn-ghost btn-sm"
            type="button"
            @click="toggleAll"
          >
            {{ allSelected ? '取消全选' : '全选' }}
          </button>
        </div>

        <EmptyState
          v-if="readyVersions.length === 0"
          title="暂无可用于索引的版本"
          description="请先在“资料”页上传 PDF 并等待解析就绪。解析失败或已撤销的版本不能加入索引。"
        />

        <ul v-else class="version-picker">
          <li v-for="entry in readyVersions" :key="entry.version.version_id">
            <label class="picker-item" :for="`idx-${entry.version.version_id}`">
              <input
                :id="`idx-${entry.version.version_id}`"
                v-model="selectedIds"
                type="checkbox"
                :value="entry.version.version_id"
              />
              <span class="picker-main">
                <span class="picker-title">{{ entry.title }}</span>
                <span class="picker-meta">
                  第 {{ entry.version.version_no }} 版 ·
                  {{ entry.version.original_filename }} ·
                  {{ entry.version.page_count ?? '—' }} 页 ·
                  {{ entry.version.chunk_count ?? '—' }} 个片段
                </span>
              </span>
              <StatusBadge
                :label="versionStatusMeta(entry.version.status).label"
                :tone="versionStatusMeta(entry.version.status).tone"
              />
            </label>
          </li>
        </ul>

        <div v-if="readyVersions.length" class="index-actions">
          <span class="field-hint">
            已选择 {{ selectedIds.length }} / {{ readyVersions.length }} 个版本
          </span>
          <button
            class="btn btn-primary"
            type="button"
            :disabled="creating || selectedIds.length === 0"
            @click="createIndex"
          >
            {{ creating ? '提交中…' : '构建索引' }}
          </button>
        </div>

        <p v-if="createNotice" class="notice notice-success" role="status">{{ createNotice }}</p>

        <ErrorNotice
          v-if="createError"
          :message="messageOf(createError)"
          :request-id="requestIdOf(createError)"
          :retryable="false"
        />
      </section>

      <section
        v-if="currentIndex"
        class="card index-section"
        aria-labelledby="index-current-title"
      >
        <div class="section-heading-row">
          <div>
            <h3 id="index-current-title">本次索引构建</h3>
            <p class="field-hint">索引编号 <code>{{ shortId(currentIndex.index_id, 12) }}</code></p>
          </div>
          <StatusBadge
            v-if="currentIndexMeta"
            :label="currentIndexMeta.label"
            :tone="currentIndexMeta.tone"
          />
        </div>

        <dl class="meta-grid">
          <div>
            <dt>包含版本</dt>
            <dd>{{ currentIndex.version_ids.length }} 个</dd>
          </div>
          <div>
            <dt>文本片段</dt>
            <dd>{{ currentIndex.chunk_count ?? '—' }}</dd>
          </div>
          <div>
            <dt>创建时间</dt>
            <dd>{{ formatDateTime(currentIndex.created_at) }}</dd>
          </div>
          <div>
            <dt>构建完成</dt>
            <dd>{{ formatDateTime(currentIndex.built_at) }}</dd>
          </div>
        </dl>

        <p v-if="currentIndex.error_code" class="text-danger">
          构建错误码：<code>{{ currentIndex.error_code }}</code>
        </p>

        <p v-if="indexPolling" class="polling-note" role="status">
          <span class="spinner" aria-hidden="true"></span>
          正在轮询索引状态…
        </p>

        <ErrorNotice
          v-if="indexError"
          :message="messageOf(indexError)"
          :request-id="requestIdOf(indexError)"
          retry-label="继续查询"
          @retry="resumeIndexPolling"
        />

        <div v-if="currentIndex.status === 'ready'" class="publish-box">
          <p>
            构建完成，可以发布。发布后该索引成为课程活跃索引，学生会基于它获得带引用的回答。
          </p>
          <button
            class="btn btn-primary"
            type="button"
            :disabled="publishing"
            @click="publishIndex"
          >
            {{ publishing ? '发布中…' : '发布索引' }}
          </button>
        </div>

        <p v-if="currentIndex.status === 'failed'" class="notice notice-danger">
          索引构建失败，无法发布。请检查版本状态与上方错误码，修复后重新选择版本构建。
        </p>

        <p v-if="currentIndex.status === 'published'" class="notice notice-success">
          该索引已发布为课程活跃索引。
        </p>

        <p v-if="publishNotice" class="notice notice-success" role="status">{{ publishNotice }}</p>

        <ErrorNotice
          v-if="publishError"
          :message="messageOf(publishError)"
          :request-id="requestIdOf(publishError)"
          :retry-label="publishConflict ? '刷新课程状态' : '重试发布'"
          @retry="retryPublish"
        />

        <div v-if="currentJob" class="job-inline">
          <p class="field-hint">
            构建任务：{{ jobTypeLabel(currentJob.job_type) }} ·
            {{ jobStatusMeta(currentJob.status).label }} · 尝试
            {{ currentJob.attempts }} / {{ currentJob.max_attempts }}
          </p>
        </div>
      </section>

      <section class="card index-section" aria-labelledby="index-jobs-title">
        <div class="section-heading-row">
          <div>
            <h3 id="index-jobs-title">最近任务</h3>
            <p class="field-hint">展示该课程最近 50 条后台任务，处理中会自动刷新。</p>
          </div>
          <button class="btn btn-ghost btn-sm" type="button" @click="loadJobs">刷新任务</button>
        </div>

        <LoadingBlock v-if="jobsLoading && jobs.length === 0" message="正在加载任务列表…" compact />

        <ErrorNotice
          v-else-if="jobsError"
          :message="messageOf(jobsError)"
          :request-id="requestIdOf(jobsError)"
          @retry="loadJobs"
        />

        <EmptyState
          v-else-if="jobs.length === 0"
          title="暂无任务记录"
          description="上传 PDF 或构建索引后，后台任务会显示在这里。"
        />

        <div v-else class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th scope="col">任务类型</th>
                <th scope="col">状态</th>
                <th scope="col">尝试次数</th>
                <th scope="col">错误</th>
                <th scope="col">创建时间</th>
                <th scope="col">完成时间</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="job in jobs" :key="job.job_id">
                <td>{{ jobTypeLabel(job.job_type) }}</td>
                <td>
                  <StatusBadge
                    :label="jobStatusMeta(job.status).label"
                    :tone="jobStatusMeta(job.status).tone"
                  />
                </td>
                <td>{{ job.attempts }} / {{ job.max_attempts }}</td>
                <td class="cell-wrap">
                  <template v-if="job.error_code">
                    <code>{{ job.error_code }}</code>
                    <span v-if="job.error_message" class="field-hint">
                      {{ job.error_message }}
                    </span>
                  </template>
                  <template v-else>—</template>
                </td>
                <td>{{ formatDateTime(job.created_at) }}</td>
                <td>{{ formatDateTime(job.finished_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="card index-section" aria-labelledby="index-history-title">
        <div class="section-heading-row">
          <div>
            <h3 id="index-history-title">最近索引构建</h3>
            <p class="field-hint">仅展示最近 8 条，便于确认活跃索引与历史构建结果。</p>
          </div>
          <button class="btn btn-ghost btn-sm" type="button" @click="loadIndexes">
            刷新索引
          </button>
        </div>

        <LoadingBlock
          v-if="indexesLoading && recentIndexes.length === 0"
          message="正在加载索引记录…"
          compact
        />

        <ErrorNotice
          v-else-if="indexesError"
          :message="messageOf(indexesError)"
          :request-id="requestIdOf(indexesError)"
          @retry="loadIndexes"
        />

        <EmptyState
          v-else-if="recentIndexes.length === 0"
          title="还没有索引构建记录"
          description="选择至少一个已就绪版本后构建索引。"
        />

        <ul v-else class="index-history">
          <li v-for="index in recentIndexes" :key="index.index_id" class="index-history-item">
            <div>
              <p class="index-history-id">
                <code>{{ shortId(index.index_id, 12) }}</code>
                <StatusBadge
                  :label="indexStatusMeta(index.status).label"
                  :tone="indexStatusMeta(index.status).tone"
                />
                <span v-if="index.index_id === activeIndexId" class="active-tag">当前活跃</span>
              </p>
              <p class="field-hint">
                {{ index.version_ids.length }} 个版本 · {{ index.chunk_count ?? '—' }} 个片段 ·
                创建于 {{ formatDateTime(index.created_at) }}
              </p>
              <p v-if="index.error_code" class="field-hint text-danger">
                错误码 <code>{{ index.error_code }}</code>
              </p>
            </div>
          </li>
        </ul>
      </section>
    </template>
  </div>
</template>
