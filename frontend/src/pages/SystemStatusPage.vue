<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { apiFetch } from '../api/client'
import { probeHealth, type HealthProbeResult } from '../api/health'
import type { RuntimeMeta } from '../api/types'
import ErrorNotice from '../components/ErrorNotice.vue'
import LoadingBlock from '../components/LoadingBlock.vue'
import StatusBadge from '../components/StatusBadge.vue'
import { messageOf, requestIdOf } from '../utils/errors'
import { formatBytes, formatDateTime } from '../utils/format'
import { environmentLabel, vectorModeLabel, type Tone } from '../utils/labels'

const liveProbe = ref<HealthProbeResult | null>(null)
const readyProbe = ref<HealthProbeResult | null>(null)
const meta = ref<RuntimeMeta | null>(null)
const metaError = ref<unknown>(null)
const checking = ref(true)
const lastCheckedAt = ref<string | null>(null)

const liveStatus = computed<{ label: string; tone: Tone }>(() => {
  if (!liveProbe.value) return { label: '检查中', tone: 'info' }
  if (!liveProbe.value.reachable) return { label: '无法连接 API 进程', tone: 'danger' }
  if (liveProbe.value.ok && liveProbe.value.payload?.status === 'alive') {
    return { label: 'API 进程存活', tone: 'success' }
  }
  return { label: 'API 进程响应异常', tone: 'warning' }
})

const readyStatus = computed<{ label: string; tone: Tone }>(() => {
  if (!readyProbe.value) return { label: '检查中', tone: 'info' }
  if (!readyProbe.value.reachable) return { label: '无法连接 API 进程', tone: 'danger' }
  if (readyProbe.value.ok && readyProbe.value.payload?.status === 'ready') {
    return { label: '数据库就绪', tone: 'success' }
  }
  return { label: '数据库未就绪', tone: 'warning' }
})

const embeddingLabel = computed(() => {
  const embedding = meta.value?.embedding
  if (!embedding) return '—'
  if (embedding.backend === 'hash') return '开发替身嵌入（词项哈希）'
  return `${embedding.model}@${embedding.revision}`
})

const generationLabel = computed(() => meta.value?.generation.label ?? '—')

const generationIsFake = computed(() => meta.value?.generation.backend === 'fake')

async function refresh(): Promise<void> {
  checking.value = true
  metaError.value = null
  const [live, ready] = await Promise.all([
    probeHealth('/health/live'),
    probeHealth('/health/ready'),
  ])
  liveProbe.value = live
  readyProbe.value = ready
  try {
    meta.value = await apiFetch<RuntimeMeta>('/meta')
  } catch (caught) {
    metaError.value = caught
  } finally {
    lastCheckedAt.value = new Date().toISOString()
    checking.value = false
  }
}

onMounted(() => {
  void refresh()
})
</script>

<template>
  <div class="page status-page">
    <div class="page-heading page-heading-row">
      <div>
        <p class="eyebrow">系统概览</p>
        <h1>服务状态</h1>
        <p class="description">
          课程问答服务、数据库依赖与运行时模型能力。开发环境中的模型与嵌入均为替身实现。
        </p>
      </div>
      <div class="heading-actions">
        <button class="btn btn-secondary" type="button" :disabled="checking" @click="refresh">
          {{ checking ? '检查中…' : '重新检查' }}
        </button>
      </div>
    </div>

    <p v-if="lastCheckedAt" class="field-hint">上次检查：{{ formatDateTime(lastCheckedAt) }}</p>

    <LoadingBlock
      v-if="checking && !liveProbe && !readyProbe && !meta"
      message="正在检查服务状态…"
    />

    <template v-else>
      <section class="status-grid" aria-label="服务健康状态">
        <article class="card status-card">
          <div class="status-card-head">
            <h2>API 进程</h2>
            <StatusBadge :label="liveStatus.label" :tone="liveStatus.tone" />
          </div>
          <dl class="status-facts">
            <div>
              <dt>检查端点</dt>
              <dd><code>/health/live</code></dd>
            </div>
            <div>
              <dt>HTTP 状态</dt>
              <dd>{{ liveProbe?.status ?? '无法连接' }}</dd>
            </div>
            <div>
              <dt>返回内容</dt>
              <dd>{{ liveProbe?.payload?.status ?? '—' }}</dd>
            </div>
          </dl>
          <p class="field-hint">存活检查只确认 API 进程能够响应，不依赖数据库。</p>
        </article>

        <article class="card status-card">
          <div class="status-card-head">
            <h2>数据库就绪</h2>
            <StatusBadge :label="readyStatus.label" :tone="readyStatus.tone" />
          </div>
          <dl class="status-facts">
            <div>
              <dt>检查端点</dt>
              <dd><code>/health/ready</code></dd>
            </div>
            <div>
              <dt>HTTP 状态</dt>
              <dd>{{ readyProbe?.status ?? '无法连接' }}</dd>
            </div>
            <div>
              <dt>返回内容</dt>
              <dd>{{ readyProbe?.payload?.status ?? '—' }}</dd>
            </div>
          </dl>
          <p class="field-hint">
            就绪检查执行数据库连通性检查；503 表示依赖未就绪，不代表进程退出。
          </p>
        </article>

        <article class="card status-card">
          <div class="status-card-head">
            <h2>向量检索模式</h2>
            <StatusBadge
              :label="meta ? vectorModeLabel(meta.vector_mode) : '尚未读取'"
              :tone="meta ? 'info' : 'neutral'"
            />
          </div>
          <dl class="status-facts">
            <div>
              <dt>模式值</dt>
              <dd><code>{{ meta?.vector_mode ?? '—' }}</code></dd>
            </div>
            <div>
              <dt>检索方式</dt>
              <dd>精确余弦排序，不使用近似索引</dd>
            </div>
          </dl>
          <p class="field-hint">
            pgvector 模式在数据库内排序；float8[] 模式由应用层排序，两者语义一致。
          </p>
        </article>

        <article class="card status-card">
          <div class="status-card-head">
            <h2>运行环境</h2>
            <StatusBadge
              :label="meta ? environmentLabel(meta.environment) : '尚未读取'"
              tone="neutral"
            />
          </div>
          <dl class="status-facts">
            <div>
              <dt>环境标识</dt>
              <dd><code>{{ meta?.environment ?? '—' }}</code></dd>
            </div>
            <div>
              <dt>元数据请求编号</dt>
              <dd><code>{{ meta?.request_id ?? '—' }}</code></dd>
            </div>
          </dl>
        </article>
      </section>

      <h2 class="section-title">运行时能力与限制</h2>

      <LoadingBlock v-if="!meta && checking" message="正在读取运行时能力…" compact />

      <ErrorNotice
        v-else-if="metaError"
        :message="messageOf(metaError)"
        :request-id="requestIdOf(metaError)"
        @retry="refresh"
      />

      <section v-else-if="meta" class="capability-grid" aria-label="模型与限制">
        <article class="card capability-card">
          <div class="status-card-head">
            <h2>生成模型</h2>
            <StatusBadge
              :label="generationIsFake ? '开发替身模型' : '外部生成模型'"
              :tone="generationIsFake ? 'warning' : 'info'"
            />
          </div>
          <p class="capability-label">{{ generationLabel }}</p>
          <dl class="status-facts">
            <div>
              <dt>后端</dt>
              <dd><code>{{ meta.generation.backend }}</code></dd>
            </div>
            <div>
              <dt>端点类型</dt>
              <dd>{{ meta.generation.external ? '外部模型端点' : '本地 / 校园端点' }}</dd>
            </div>
          </dl>
          <p v-if="generationIsFake" class="field-hint">
            开发替身模型是抽取式基线，不是大语言模型；回答能力仅用于验证检索、引用和溯源流程。
          </p>
        </article>

        <article class="card capability-card">
          <div class="status-card-head">
            <h2>嵌入模型</h2>
            <StatusBadge
              :label="meta.embedding.backend === 'hash' ? '开发替身嵌入' : '语义嵌入模型'"
              :tone="meta.embedding.backend === 'hash' ? 'warning' : 'info'"
            />
          </div>
          <p class="capability-label">{{ embeddingLabel }}</p>
          <dl class="status-facts">
            <div>
              <dt>模型标识</dt>
              <dd><code>{{ meta.embedding.model }}</code></dd>
            </div>
            <div>
              <dt>修订版本</dt>
              <dd><code>{{ meta.embedding.revision }}</code></dd>
            </div>
            <div>
              <dt>维度</dt>
              <dd>{{ meta.embedding.dimension }} 维</dd>
            </div>
          </dl>
          <p v-if="meta.embedding.backend === 'hash'" class="field-hint">
            开发替身嵌入使用词项哈希，不是语义模型；向量召回效果不代表真实嵌入模型表现。
          </p>
        </article>

        <article class="card capability-card">
          <div class="status-card-head">
            <h2>OCR</h2>
            <StatusBadge
              :label="meta.ocr?.enabled ? '已启用（本地）' : '未启用'"
              :tone="meta.ocr?.enabled ? 'info' : 'neutral'"
            />
          </div>
          <p class="capability-label">{{ meta.ocr?.note ?? '未配置 OCR 后端。' }}</p>
          <dl class="status-facts">
            <div>
              <dt>后端</dt>
              <dd><code>{{ meta.ocr?.backend ?? 'none' }}</code></dd>
            </div>
            <div>
              <dt>处理范围</dt>
              <dd>仅无可提取文本的扫描页</dd>
            </div>
          </dl>
          <p class="field-hint">
            OCR 是可选能力，识别结果可能有错字；导入后应使用页级预览抽查。单文件仍需 ≤30 MiB、≤300 页。
          </p>
        </article>

        <article class="card capability-card">
          <div class="status-card-head">
            <h2>服务限制</h2>
            <StatusBadge label="来自 GET /api/v1/meta" tone="neutral" :dot="false" />
          </div>
          <dl class="status-facts">
            <div>
              <dt>单个 PDF 上传上限</dt>
              <dd>{{ formatBytes(meta.limits.max_upload_bytes) }}</dd>
            </div>
            <div>
              <dt>PDF 页数上限</dt>
              <dd>{{ meta.limits.max_pdf_pages }} 页</dd>
            </div>
            <div>
              <dt>问题长度上限</dt>
              <dd>{{ meta.limits.question_max_chars }} 字符</dd>
            </div>
            <div>
              <dt>最终引用证据数</dt>
              <dd>{{ meta.limits.final_top_k }} 条</dd>
            </div>
          </dl>
        </article>
      </section>

      <p class="notice notice-warning">
        <strong>演示与替身提示：</strong>
        开发环境生成模型为“开发替身模型（抽取式基线，非大语言模型）”，嵌入为“开发替身嵌入（词项哈希）”。
        演示课程使用合成演示语料，仅用于功能、权限与证据溯源流程演示，不代表真实课程资料或真实模型效果。
      </p>

      <p class="scope-note">
        本页只读展示服务状态，不包含模型端点、密钥或内部拓扑信息。
      </p>
    </template>
  </div>
</template>
