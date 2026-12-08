<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { apiFetch } from '../../api/client'
import type {
  FeedbackItem,
  FeedbackListResponse,
  FeedbackStatus,
} from '../../api/types'
import EmptyState from '../../components/EmptyState.vue'
import ErrorNotice from '../../components/ErrorNotice.vue'
import LoadingBlock from '../../components/LoadingBlock.vue'
import StatusBadge from '../../components/StatusBadge.vue'
import { messageOf, requestIdOf } from '../../utils/errors'
import { formatDateTime, truncate } from '../../utils/format'
import { feedbackStatusMeta, ratingLabel, ratingTone, reasonLabel } from '../../utils/labels'

interface FeedbackDraft {
  status: FeedbackStatus
  handled_note: string
  saving: boolean
  saved: boolean
  error: unknown
}

const props = defineProps<{ courseId: string }>()

const items = ref<FeedbackItem[]>([])
const loading = ref(true)
const error = ref<unknown>(null)
const filter = ref<'all' | FeedbackStatus>('all')
const drafts = reactive<Record<string, FeedbackDraft>>({})

const filteredItems = computed(() =>
  filter.value === 'all'
    ? items.value
    : items.value.filter((item) => item.status === filter.value),
)

async function loadFeedback(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const response = await apiFetch<FeedbackListResponse>(
      `/courses/${props.courseId}/feedback`,
    )
    items.value = response.items
    for (const key of Object.keys(drafts)) delete drafts[key]
    for (const item of response.items) {
      drafts[item.feedback_id] = {
        status: item.status,
        handled_note: item.handled_note ?? '',
        saving: false,
        saved: false,
        error: null,
      }
    }
  } catch (caught) {
    error.value = caught
  } finally {
    loading.value = false
  }
}

async function save(item: FeedbackItem): Promise<void> {
  const draft = drafts[item.feedback_id]
  if (!draft || draft.saving) return
  draft.saving = true
  draft.saved = false
  draft.error = null
  try {
    const response = await apiFetch<{ feedback_id: string; status: FeedbackStatus }>(
      `/feedback/${item.feedback_id}`,
      {
        method: 'PATCH',
        body: { status: draft.status, handled_note: draft.handled_note },
      },
    )
    item.status = response.status
    item.handled_note = draft.handled_note
    draft.status = response.status
    draft.saved = true
  } catch (caught) {
    draft.error = caught
  } finally {
    draft.saving = false
  }
}

onMounted(() => {
  void loadFeedback()
})
</script>

<template>
  <div class="feedback-tab">
    <div class="tab-heading">
      <div>
        <h2>学生反馈</h2>
        <p class="description">
          查看学生对本人回答的反馈，记录处理状态与备注，用于改进资料与问答质量。
        </p>
      </div>
      <button class="btn btn-secondary" type="button" @click="loadFeedback">刷新反馈</button>
    </div>

    <p class="notice notice-info">
      反馈只能由提问学生对本人收到的回答提交；教师处理状态与备注仅用于教学改进记录。
    </p>

    <div class="toolbar">
      <div class="field toolbar-field">
        <label class="field-label" for="feedback-filter">状态筛选</label>
        <select id="feedback-filter" v-model="filter" class="select">
          <option value="all">全部状态</option>
          <option value="open">待处理</option>
          <option value="processing">处理中</option>
          <option value="resolved">已解决</option>
        </select>
      </div>
      <span class="muted">共 {{ items.length }} 条反馈，当前显示 {{ filteredItems.length }} 条</span>
    </div>

    <LoadingBlock v-if="loading" message="正在加载反馈…" />

    <ErrorNotice
      v-else-if="error"
      :message="messageOf(error)"
      :request-id="requestIdOf(error)"
      @retry="loadFeedback"
    />

    <template v-else>
      <EmptyState
        v-if="items.length === 0"
        title="暂无学生反馈"
        description="学生在问答页对已回答的内容提交反馈后，会显示在这里。"
      />

      <EmptyState
        v-else-if="filteredItems.length === 0"
        title="当前筛选下没有反馈"
        description="尝试切换状态筛选查看其他反馈。"
      />

      <ul v-else class="feedback-list">
        <li v-for="item in filteredItems" :key="item.feedback_id">
          <article class="feedback-card card">
            <div class="feedback-head">
              <div class="feedback-head-main">
                <StatusBadge
                  :label="ratingLabel(item.rating)"
                  :tone="ratingTone(item.rating)"
                />
                <span class="feedback-reason">{{ reasonLabel(item.reason_category) }}</span>
                <span class="muted">
                  学生：{{ item.student.display_name ?? '未知' }}
                  <template v-if="item.student.username">（@{{ item.student.username }}）</template>
                </span>
              </div>
              <StatusBadge
                :label="feedbackStatusMeta(item.status).label"
                :tone="feedbackStatusMeta(item.status).tone"
              />
            </div>

            <dl class="meta-grid">
              <div>
                <dt>提交时间</dt>
                <dd>{{ formatDateTime(item.created_at) }}</dd>
              </div>
              <div>
                <dt>更新时间</dt>
                <dd>{{ formatDateTime(item.updated_at) }}</dd>
              </div>
              <div>
                <dt>引用证据</dt>
                <dd>
                  <template v-if="item.citations.length">
                    <span
                      v-for="citation in item.citations"
                      :key="`${citation.label}-${citation.page_no}`"
                      class="static-citation"
                    >
                      {{ citation.label }} · 第 {{ citation.page_no }} 页
                    </span>
                  </template>
                  <template v-else>—</template>
                </dd>
              </div>
            </dl>

            <div class="feedback-block">
              <p class="feedback-block-label">问题</p>
              <p>{{ item.question || '（问题内容不可用）' }}</p>
            </div>

            <div class="feedback-block">
              <p class="feedback-block-label">答案摘要</p>
              <p>{{ truncate(item.answer, 180) }}</p>
              <details v-if="item.answer.length > 180" class="answer-details">
                <summary>查看完整回答</summary>
                <p class="answer-full">{{ item.answer }}</p>
              </details>
            </div>

            <div v-if="item.comment" class="feedback-block">
              <p class="feedback-block-label">学生补充说明</p>
              <p>{{ item.comment }}</p>
            </div>

            <div class="feedback-handle">
              <div class="field">
                <label class="field-label" :for="`feedback-status-${item.feedback_id}`">
                  处理状态
                </label>
                <select
                  :id="`feedback-status-${item.feedback_id}`"
                  v-model="drafts[item.feedback_id].status"
                  class="select"
                >
                  <option value="open">待处理</option>
                  <option value="processing">处理中</option>
                  <option value="resolved">已解决</option>
                </select>
              </div>
              <div class="field">
                <label class="field-label" :for="`feedback-note-${item.feedback_id}`">
                  处理备注
                </label>
                <textarea
                  :id="`feedback-note-${item.feedback_id}`"
                  v-model="drafts[item.feedback_id].handled_note"
                  class="textarea"
                  rows="3"
                  maxlength="512"
                  placeholder="例如：已补充相关讲义页面，后续索引将包含该版本"
                ></textarea>
              </div>
              <div class="form-actions">
                <span v-if="drafts[item.feedback_id].saved" class="text-success" role="status">
                  已保存处理结果
                </span>
                <button
                  class="btn btn-primary btn-sm"
                  type="button"
                  :disabled="drafts[item.feedback_id].saving"
                  @click="save(item)"
                >
                  {{ drafts[item.feedback_id].saving ? '保存中…' : '保存处理结果' }}
                </button>
              </div>

              <ErrorNotice
                v-if="drafts[item.feedback_id].error"
                :message="messageOf(drafts[item.feedback_id].error)"
                :request-id="requestIdOf(drafts[item.feedback_id].error)"
                :retryable="false"
              />
            </div>
          </article>
        </li>
      </ul>
    </template>
  </div>
</template>
