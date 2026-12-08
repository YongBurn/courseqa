<script setup lang="ts">
import { ref, watch } from 'vue'
import { apiFetch } from '../api/client'
import type {
  CitationDetail,
  CitationDetailResponse,
  DocumentVersionListResponse,
} from '../api/types'
import { messageOf, requestIdOf } from '../utils/errors'
import ErrorNotice from './ErrorNotice.vue'
import LoadingBlock from './LoadingBlock.vue'
import ModalDialog from './ModalDialog.vue'

const props = defineProps<{
  open: boolean
  citationId: string | null
}>()

const emit = defineEmits<{ close: [] }>()

const detail = ref<CitationDetail | null>(null)
const versionNo = ref<number | null>(null)
const versionLookupLoading = ref(false)
const loading = ref(false)
const error = ref<unknown>(null)

let loadToken = 0
let versionToken = 0

async function loadVersionNo(citation: CitationDetail, token: number): Promise<void> {
  versionToken += 1
  const ownToken = versionToken
  versionNo.value = null
  versionLookupLoading.value = true
  try {
    const response = await apiFetch<DocumentVersionListResponse>(
      `/documents/${citation.document_id}/versions`,
    )
    if (token !== loadToken || ownToken !== versionToken) return
    const match = response.items.find((item) => item.version_id === citation.version_id)
    versionNo.value = match ? match.version_no : null
  } catch {
    if (token === loadToken && ownToken === versionToken) versionNo.value = null
  } finally {
    if (token === loadToken && ownToken === versionToken) versionLookupLoading.value = false
  }
}

async function load(): Promise<void> {
  const id = props.citationId
  if (!id) return
  loadToken += 1
  const token = loadToken
  detail.value = null
  versionNo.value = null
  versionLookupLoading.value = false
  error.value = null
  loading.value = true
  try {
    const response = await apiFetch<CitationDetailResponse>(`/citations/${id}`)
    if (token !== loadToken) return
    detail.value = response.citation
    loading.value = false
    void loadVersionNo(response.citation, token)
  } catch (caught) {
    if (token !== loadToken) return
    error.value = caught
    loading.value = false
  }
}

watch(
  [() => props.open, () => props.citationId],
  ([open]) => {
    if (open) {
      void load()
    }
  },
  { immediate: true },
)
</script>

<template>
  <ModalDialog
    :open="open"
    title="引用详情"
    variant="drawer"
    size="md"
    @close="emit('close')"
  >
    <LoadingBlock v-if="loading" message="正在读取引用详情…" />

    <ErrorNotice
      v-else-if="error"
      :message="messageOf(error)"
      :request-id="requestIdOf(error)"
      @retry="load"
    />

    <div v-else-if="detail" class="citation-detail">
      <div class="citation-label-row">
        <span class="citation-label">{{ detail.label }}</span>
        <span class="muted">第 {{ detail.claim_no }} 条论述的引用证据</span>
      </div>

      <dl class="detail-list">
        <div>
          <dt>文档</dt>
          <dd>{{ detail.document_title }}</dd>
        </div>
        <div>
          <dt>版本</dt>
          <dd>
            <template v-if="versionNo !== null">第 {{ versionNo }} 版</template>
            <template v-else-if="versionLookupLoading">正在查询…</template>
            <template v-else>—</template>
          </dd>
        </div>
        <div>
          <dt>页码</dt>
          <dd>第 {{ detail.page_no }} 页</dd>
        </div>
      </dl>

      <p v-if="!versionLookupLoading && versionNo === null" class="field-hint">
        引用接口未返回版本号，已尝试从资料版本列表补全；可依据文档标题与页码定位原文。
      </p>

      <figure class="citation-quote">
        <blockquote>{{ detail.quote }}</blockquote>
        <figcaption>引用原文</figcaption>
      </figure>

      <figure v-if="detail.page_image_url" class="citation-page-image">
        <a :href="detail.page_image_url" target="_blank" rel="noopener noreferrer">
          <img
            :src="detail.page_image_url"
            :alt="`${detail.document_title} 第 ${detail.page_no} 页图像`"
            loading="lazy"
          />
        </a>
        <figcaption>引用页图像，点击可在新标签页放大</figcaption>
      </figure>

      <details v-if="detail.page_text" class="citation-page-text" open>
        <summary>本页原文（不依赖 PDF 阅读器）</summary>
        <p v-if="detail.page_warning" class="field-hint">{{ detail.page_warning }}</p>
        <pre>{{ detail.page_text }}</pre>
      </details>
      <p v-else class="field-hint">
        当前版本没有可用的页文本，请用下方按钮打开 PDF 后定位到第 {{ detail.page_no }} 页。
      </p>

      <div v-if="detail.question" class="citation-context">
        <p class="context-label">对应问题</p>
        <p>{{ detail.question }}</p>
      </div>

      <div class="citation-actions">
        <a
          class="btn btn-primary"
          :href="detail.source_url"
          target="_blank"
          rel="noopener noreferrer"
        >
          打开原 PDF 第 {{ detail.page_no }} 页
        </a>
        <p class="source-url">来源地址：<code>{{ detail.source_url }}</code></p>
      </div>
    </div>

    <template #footer>
      <button class="btn btn-secondary" type="button" @click="emit('close')">关闭</button>
    </template>
  </ModalDialog>
</template>
