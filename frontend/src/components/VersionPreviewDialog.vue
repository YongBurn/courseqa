<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { apiFetch } from '../api/client'
import type { VersionPreviewResponse } from '../api/types'
import { messageOf, requestIdOf } from '../utils/errors'
import ErrorNotice from './ErrorNotice.vue'
import LoadingBlock from './LoadingBlock.vue'
import ModalDialog from './ModalDialog.vue'
import StatusBadge from './StatusBadge.vue'

const props = defineProps<{
  open: boolean
  versionId: string | null
}>()

const emit = defineEmits<{ close: [] }>()

const page = ref(1)
const data = ref<VersionPreviewResponse | null>(null)
const loading = ref(false)
const error = ref<unknown>(null)

let loadToken = 0

const totalPages = computed(() => data.value?.page_count ?? 0)
const canPrevious = computed(() => page.value > 1 && !loading.value)
const canNext = computed(
  () => totalPages.value > 0 && page.value < totalPages.value && !loading.value,
)

async function load(targetPage: number): Promise<void> {
  const id = props.versionId
  if (!id) return
  loadToken += 1
  const token = loadToken
  loading.value = true
  error.value = null
  try {
    const response = await apiFetch<VersionPreviewResponse>(
      `/versions/${id}/preview?page=${targetPage}`,
    )
    if (token !== loadToken) return
    data.value = response
    page.value = targetPage
  } catch (caught) {
    if (token !== loadToken) return
    error.value = caught
  } finally {
    if (token === loadToken) loading.value = false
  }
}

function go(delta: number): void {
  const next = page.value + delta
  if (next < 1 || (totalPages.value > 0 && next > totalPages.value)) return
  void load(next)
}

watch(
  [() => props.open, () => props.versionId],
  ([open]) => {
    if (!open) return
    page.value = 1
    data.value = null
    error.value = null
    void load(1)
  },
  { immediate: true },
)
</script>

<template>
  <ModalDialog
    :open="open"
    :title="data?.version ? `页级预览 · 第 ${data.version.version_no} 版` : '页级预览'"
    size="xl"
    @close="emit('close')"
  >
    <div v-if="data" class="preview-summary">
      <div>
        <p class="preview-filename">{{ data.version.original_filename }}</p>
        <p class="field-hint">
          共 {{ data.page_count }} 页 · 空白页 {{ data.empty_page_count }} 页
        </p>
      </div>
      <StatusBadge
        v-if="data.page"
        :label="data.page.is_empty ? '本页无可提取文本' : `本页 ${data.page.char_count} 字符`"
        :tone="data.page.is_empty ? 'warning' : 'neutral'"
      />
    </div>

    <div class="preview-nav" aria-label="预览翻页">
      <button
        class="btn btn-secondary btn-sm"
        type="button"
        :disabled="!canPrevious"
        @click="go(-1)"
      >
        上一页
      </button>
      <span class="preview-page-indicator" aria-live="polite">
        第 {{ page }} / {{ totalPages || '—' }} 页
      </span>
      <button class="btn btn-secondary btn-sm" type="button" :disabled="!canNext" @click="go(1)">
        下一页
      </button>
    </div>

    <LoadingBlock v-if="loading" message="正在读取页面文本…" />

    <ErrorNotice
      v-else-if="error"
      :message="messageOf(error)"
      :request-id="requestIdOf(error)"
      @retry="load(page)"
    />

    <template v-else-if="data">
      <p v-if="data.page?.warning" class="notice notice-warning">{{ data.page.warning }}</p>

      <pre v-if="data.page && data.page.text" class="preview-text">{{ data.page.text }}</pre>
      <div v-else class="empty-state is-inline">
        <p class="empty-title">本页没有可提取的文本</p>
        <p class="empty-description">
          可能是扫描页或图片页，系统不会对其编造文字。可打开原 PDF 对照查看。
        </p>
      </div>

      <p class="field-hint">
        预览文本由服务端从 PDF 提取，最多显示 8000 字符，排版可能与原文件不同。
      </p>
    </template>

    <template #footer>
      <button class="btn btn-secondary" type="button" @click="emit('close')">关闭</button>
    </template>
  </ModalDialog>
</template>
