<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ApiError, apiFetch } from '../api/client'
import type { Job } from '../api/types'
import { messageOf, requestIdOf } from '../utils/errors'
import { formatDateTime, shortId } from '../utils/format'
import { jobStatusMeta, jobTypeLabel } from '../utils/labels'
import ErrorNotice from './ErrorNotice.vue'
import LoadingBlock from './LoadingBlock.vue'
import StatusBadge from './StatusBadge.vue'

const props = withDefaults(
  defineProps<{
    jobId: string
    initialJob?: Job | null
    pollInterval?: number
    compact?: boolean
  }>(),
  { initialJob: null, pollInterval: 1500, compact: false },
)

const emit = defineEmits<{ update: [job: Job]; terminal: [job: Job] }>()

const job = ref<Job | null>(props.initialJob)
const loading = ref(false)
const error = ref<unknown>(null)

let timer: ReturnType<typeof setTimeout> | null = null
let activeId = ''
let terminalNotified = false

const isTerminal = (value: Job | null): boolean =>
  value !== null && ['succeeded', 'failed', 'cancelled'].includes(value.status)

const terminal = computed(() => isTerminal(job.value))
const statusMeta = computed(() => jobStatusMeta(job.value?.status ?? 'queued'))

function clearTimer(): void {
  if (timer !== null) {
    clearTimeout(timer)
    timer = null
  }
}

function notifyTerminal(value: Job): void {
  if (terminalNotified) return
  terminalNotified = true
  emit('terminal', value)
}

function schedule(id: string): void {
  clearTimer()
  timer = setTimeout(() => {
    if (activeId === id) void refresh()
  }, props.pollInterval)
}

async function refresh(manual = false): Promise<void> {
  const id = props.jobId
  if (!id) return
  clearTimer()
  if (manual) error.value = null
  if (!job.value) loading.value = true
  try {
    const response = await apiFetch<{ job: Job }>(`/jobs/${id}`)
    if (activeId !== id) return
    job.value = response.job
    error.value = null
    emit('update', response.job)
    if (isTerminal(response.job)) {
      notifyTerminal(response.job)
      return
    }
    schedule(id)
  } catch (caught) {
    if (activeId !== id) return
    if (caught instanceof ApiError && caught.code === 'ABORTED') return
    error.value = caught
  } finally {
    if (activeId === id) loading.value = false
  }
}

function start(): void {
  clearTimer()
  activeId = props.jobId
  error.value = null
  job.value = props.initialJob
  loading.value = false
  terminalNotified = isTerminal(job.value)
  if (!activeId) return
  if (terminal.value) return
  void refresh()
}

watch(() => props.jobId, start, { immediate: true })

watch(
  () => props.initialJob,
  (value) => {
    if (!value || value.job_id !== props.jobId) return
    job.value = value
    if (isTerminal(value)) {
      terminalNotified = true
    }
  },
)

onBeforeUnmount(() => {
  activeId = ''
  clearTimer()
})
</script>

<template>
  <div class="job-panel" :class="{ 'is-compact': compact }">
    <div class="job-head">
      <div>
        <p class="job-title">{{ job ? jobTypeLabel(job.job_type) : '后台任务状态' }}</p>
        <p class="job-subtitle">任务编号 <code>{{ shortId(jobId, 12) }}</code></p>
      </div>
      <StatusBadge v-if="job" :label="statusMeta.label" :tone="statusMeta.tone" />
      <StatusBadge v-else label="读取中" tone="info" />
    </div>

    <LoadingBlock v-if="loading && !job" message="正在读取任务状态…" compact />

    <template v-else-if="job">
      <dl class="job-grid">
        <div>
          <dt>尝试次数</dt>
          <dd>{{ job.attempts }} / {{ job.max_attempts }}</dd>
        </div>
        <div>
          <dt>创建时间</dt>
          <dd>{{ formatDateTime(job.created_at) }}</dd>
        </div>
        <div>
          <dt>开始时间</dt>
          <dd>{{ formatDateTime(job.started_at) }}</dd>
        </div>
        <div>
          <dt>完成时间</dt>
          <dd>{{ formatDateTime(job.finished_at) }}</dd>
        </div>
      </dl>

      <p v-if="job.error_code" class="job-error">
        错误码：<code>{{ job.error_code }}</code>
        <span v-if="job.error_message"> · {{ job.error_message }}</span>
      </p>
      <p v-if="job.status === 'failed'" class="job-hint">
        任务处理失败。请根据错误码检查资料文件，或稍后在“索引与任务”页查看任务记录。
      </p>
      <p v-else-if="job.status === 'succeeded'" class="job-hint is-success">
        任务处理完成。
      </p>
    </template>

    <ErrorNotice
      v-if="error"
      :message="messageOf(error)"
      :request-id="requestIdOf(error)"
      @retry="refresh(true)"
    />

    <div v-if="job && !terminal && !error" class="job-foot">
      <span class="job-polling" aria-live="polite">状态自动刷新中…</span>
      <button class="btn btn-ghost btn-sm" type="button" @click="refresh(true)">
        立即刷新
      </button>
    </div>
  </div>
</template>
