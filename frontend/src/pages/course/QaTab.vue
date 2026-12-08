<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { apiFetch } from '../../api/client'
import type {
  AskResponse,
  Citation,
  Course,
  FeedbackReason,
  QaMessage,
  QaMessageListResponse,
  QaSessionDetailResponse,
  QaSessionItem,
  QaSessionListResponse,
} from '../../api/types'
import CitationDrawer from '../../components/CitationDrawer.vue'
import ConfirmDialog from '../../components/ConfirmDialog.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorNotice from '../../components/ErrorNotice.vue'
import LoadingBlock from '../../components/LoadingBlock.vue'
import StatusBadge from '../../components/StatusBadge.vue'
import { messageOf, requestIdOf } from '../../utils/errors'
import { formatDateTime, formatDuration, shortId } from '../../utils/format'
import { messageStateMeta, reasonLabel } from '../../utils/labels'

const props = defineProps<{ course: Course }>()

const sessions = ref<QaSessionItem[]>([])
const sessionsLoading = ref(true)
const sessionsError = ref<unknown>(null)
const nextCursor = ref<string | null>(null)
const loadingMore = ref(false)

const sessionTitle = ref('')
const creatingSession = ref(false)
const createSessionError = ref<unknown>(null)

const selectedSessionId = ref<string | null>(null)
const messages = ref<QaMessage[]>([])
const messagesLoading = ref(false)
const messagesError = ref<unknown>(null)

const draft = ref('')
const sending = ref(false)
const sendError = ref<unknown>(null)
const lastQuestion = ref('')

const messagesPanel = ref<HTMLElement | null>(null)
const composerInput = ref<HTMLTextAreaElement | null>(null)

const citationOpen = ref(false)
const citationId = ref<string | null>(null)

const deleteTarget = ref<QaSessionItem | null>(null)
const deleting = ref(false)
const deleteError = ref<unknown>(null)

const feedbackOpenFor = ref<string | null>(null)
const feedbackReason = ref<string>('incorrect_answer')
const feedbackComment = ref('')
const feedbackBusy = ref<string | null>(null)
const feedbackDone = reactive<Record<string, boolean>>({})
const feedbackError = ref<unknown>(null)
const feedbackErrorFor = ref<string | null>(null)

const FEEDBACK_REASONS: FeedbackReason[] = [
  'incorrect_answer',
  'missing_evidence',
  'citation_unsupported',
  'hard_to_understand',
  'other',
]

const selectedSession = computed(
  () => sessions.value.find((item) => item.session_id === selectedSessionId.value) ?? null,
)

let messageToken = 0

async function scrollToBottom(): Promise<void> {
  await nextTick()
  const panel = messagesPanel.value
  if (panel) panel.scrollTop = panel.scrollHeight
}

async function loadMessages(silent = false): Promise<void> {
  const id = selectedSessionId.value
  if (!id) {
    messages.value = []
    messagesError.value = null
    return
  }
  messageToken += 1
  const token = messageToken
  if (!silent) messagesLoading.value = true
  messagesError.value = null
  try {
    const response = await apiFetch<QaMessageListResponse>(`/sessions/${id}/messages`)
    if (token !== messageToken) return
    messages.value = response.items
    await scrollToBottom()
  } catch (caught) {
    if (token !== messageToken) return
    messagesError.value = caught
  } finally {
    if (token === messageToken) messagesLoading.value = false
  }
}

async function selectSession(sessionId: string): Promise<void> {
  if (selectedSessionId.value === sessionId && messages.value.length > 0) return
  selectedSessionId.value = sessionId
  messages.value = []
  await loadMessages()
}

async function loadSessions(selectFirst = false): Promise<void> {
  sessionsLoading.value = true
  sessionsError.value = null
  try {
    const response = await apiFetch<QaSessionListResponse>(
      `/courses/${props.course.id}/sessions?limit=30`,
    )
    sessions.value = response.items
    nextCursor.value = response.next_cursor
    if (selectFirst && !selectedSessionId.value && response.items.length > 0) {
      await selectSession(response.items[0].session_id)
    }
  } catch (caught) {
    sessionsError.value = caught
  } finally {
    sessionsLoading.value = false
  }
}

async function loadMoreSessions(): Promise<void> {
  const cursor = nextCursor.value
  if (!cursor || loadingMore.value) return
  loadingMore.value = true
  sessionsError.value = null
  try {
    const response = await apiFetch<QaSessionListResponse>(
      `/courses/${props.course.id}/sessions?limit=30&cursor=${encodeURIComponent(cursor)}`,
    )
    sessions.value = [...sessions.value, ...response.items]
    nextCursor.value = response.next_cursor
  } catch (caught) {
    sessionsError.value = caught
  } finally {
    loadingMore.value = false
  }
}

async function createSessionRequest(title: string): Promise<QaSessionItem> {
  const response = await apiFetch<QaSessionDetailResponse>(
    `/courses/${props.course.id}/sessions`,
    { method: 'POST', body: { title } },
  )
  return {
    session_id: response.session.session_id,
    title: response.session.title,
    created_at: response.session.created_at,
    last_message_at: null,
  }
}

async function createNewSession(): Promise<void> {
  if (creatingSession.value) return
  creatingSession.value = true
  createSessionError.value = null
  try {
    const item = await createSessionRequest(sessionTitle.value.trim() || '新的问答')
    sessions.value = [item, ...sessions.value]
    sessionTitle.value = ''
    selectedSessionId.value = item.session_id
    messages.value = []
    messagesError.value = null
    await loadMessages()
    await nextTick()
    composerInput.value?.focus()
  } catch (caught) {
    createSessionError.value = caught
  } finally {
    creatingSession.value = false
  }
}

function validateQuestion(question: string): string | null {
  if (!question) return '请输入问题后再发送。'
  if (question.length > 1000) return '问题长度需在 1 到 1000 个字符之间。'
  return null
}

async function send(): Promise<void> {
  if (sending.value) return
  const question = draft.value.trim()
  const validation = validateQuestion(question)
  if (validation) {
    sendError.value = new Error(validation)
    return
  }

  sending.value = true
  sendError.value = null
  lastQuestion.value = question
  draft.value = ''

  try {
    let sessionId = selectedSessionId.value
    if (!sessionId) {
      const item = await createSessionRequest('新的问答')
      sessions.value = [item, ...sessions.value]
      selectedSessionId.value = item.session_id
      messages.value = []
      sessionId = item.session_id
    }

    const response = await apiFetch<AskResponse>(`/sessions/${sessionId}/messages`, {
      method: 'POST',
      body: { question },
      idempotencyKey: crypto.randomUUID(),
    })

    const sessionItem = sessions.value.find((item) => item.session_id === sessionId)
    if (sessionItem) sessionItem.last_message_at = response.answer.created_at
    await loadMessages(true)
  } catch (caught) {
    sendError.value = caught
    draft.value = question
    if (selectedSessionId.value) await loadMessages(true)
  } finally {
    sending.value = false
    await scrollToBottom()
  }
}

function openCitation(citation: Citation): void {
  citationId.value = citation.citation_id
  citationOpen.value = true
}

function lastUserQuestionFor(message: QaMessage): string | null {
  const index = messages.value.findIndex((item) => item.message_id === message.message_id)
  for (let cursor = index - 1; cursor >= 0; cursor -= 1) {
    const previous = messages.value[cursor]
    if (previous.role === 'user') return previous.content
  }
  return null
}

async function retryFrom(message: QaMessage): Promise<void> {
  const question = lastUserQuestionFor(message)
  if (!question) return
  draft.value = question
  await nextTick()
  composerInput.value?.focus()
}

function requestDelete(session: QaSessionItem): void {
  deleteTarget.value = session
  deleteError.value = null
}

async function confirmDelete(): Promise<void> {
  const target = deleteTarget.value
  if (!target || deleting.value) return
  deleting.value = true
  deleteError.value = null
  try {
    await apiFetch<{ status: string }>(`/sessions/${target.session_id}`, { method: 'DELETE' })
    sessions.value = sessions.value.filter((item) => item.session_id !== target.session_id)
    deleteTarget.value = null
    if (selectedSessionId.value === target.session_id) {
      selectedSessionId.value = null
      messages.value = []
      messagesError.value = null
      if (sessions.value.length > 0) {
        await selectSession(sessions.value[0].session_id)
      }
    }
  } catch (caught) {
    deleteError.value = caught
  } finally {
    deleting.value = false
  }
}

function toggleProblem(message: QaMessage): void {
  feedbackError.value = null
  feedbackErrorFor.value = null
  if (feedbackOpenFor.value === message.message_id) {
    feedbackOpenFor.value = null
    return
  }
  feedbackOpenFor.value = message.message_id
  feedbackReason.value = 'incorrect_answer'
  feedbackComment.value = ''
}

async function submitFeedback(
  message: QaMessage,
  rating: 'helpful' | 'problem',
): Promise<void> {
  if (feedbackBusy.value) return
  feedbackBusy.value = message.message_id
  feedbackError.value = null
  feedbackErrorFor.value = message.message_id
  try {
    const reason = rating === 'problem' ? feedbackReason.value : 'other'
    const comment = rating === 'problem' ? feedbackComment.value : ''
    await apiFetch<{ feedback: unknown }>(`/messages/${message.message_id}/feedback`, {
      method: 'PUT',
      body: { rating, reason_category: reason, comment },
    })
    feedbackDone[message.message_id] = true
    feedbackOpenFor.value = null
    feedbackComment.value = ''
  } catch (caught) {
    feedbackError.value = caught
  } finally {
    feedbackBusy.value = null
  }
}

onMounted(() => {
  void loadSessions(true)
})
</script>

<template>
  <div class="qa-tab">
    <div class="qa-layout">
      <aside class="session-panel card" aria-label="我的问答会话">
        <div class="session-head">
          <h2>我的会话</h2>
          <span class="count-badge">{{ sessions.length }}</span>
        </div>

        <form class="new-session" @submit.prevent="createNewSession">
          <label class="sr-only" for="new-session-title">新会话名称</label>
          <input
            id="new-session-title"
            v-model="sessionTitle"
            class="input input-sm"
            type="text"
            maxlength="128"
            placeholder="会话名称（可选）"
            :disabled="creatingSession"
          />
          <button class="btn btn-secondary btn-sm" type="submit" :disabled="creatingSession">
            {{ creatingSession ? '创建中…' : '新建会话' }}
          </button>
        </form>

        <ErrorNotice
          v-if="createSessionError"
          :message="messageOf(createSessionError)"
          :request-id="requestIdOf(createSessionError)"
          :retryable="false"
        />

        <LoadingBlock v-if="sessionsLoading" message="正在加载会话…" compact />

        <ErrorNotice
          v-else-if="sessionsError"
          :message="messageOf(sessionsError)"
          :request-id="requestIdOf(sessionsError)"
          @retry="loadSessions(false)"
        />

        <EmptyState
          v-else-if="sessions.length === 0"
          title="还没有会话"
          description="新建一个会话，或直接在右侧输入问题开始。"
        />

        <ul v-else class="session-list">
          <li
            v-for="session in sessions"
            :key="session.session_id"
            class="session-item"
            :class="{ 'is-active': session.session_id === selectedSessionId }"
          >
            <button
              class="session-button"
              type="button"
              :aria-current="session.session_id === selectedSessionId ? 'true' : undefined"
              @click="selectSession(session.session_id)"
            >
              <span class="session-title">{{ session.title }}</span>
              <span class="session-meta">
                {{
                  session.last_message_at
                    ? `最近提问 ${formatDateTime(session.last_message_at)}`
                    : `创建于 ${formatDateTime(session.created_at)}`
                }}
              </span>
            </button>
            <button
              class="session-delete"
              type="button"
              :aria-label="`删除会话：${session.title}`"
              @click="requestDelete(session)"
            >
              删除
            </button>
          </li>
        </ul>

        <button
          v-if="nextCursor"
          class="btn btn-ghost btn-sm load-more"
          type="button"
          :disabled="loadingMore"
          @click="loadMoreSessions"
        >
          {{ loadingMore ? '加载中…' : '加载更多会话' }}
        </button>
      </aside>

      <section class="qa-main card" aria-label="问答消息">
        <header class="qa-main-head">
          <div>
            <p class="eyebrow">证据约束问答</p>
            <h2>{{ selectedSession ? selectedSession.title : '新的问答' }}</h2>
            <p class="description">
              回答只基于课程已发布索引中的资料；证据不足时系统会明确拒答，并给出缺失信息说明。
            </p>
          </div>
          <button
            v-if="selectedSession"
            class="btn btn-ghost btn-sm"
            type="button"
            @click="requestDelete(selectedSession)"
          >
            删除当前会话
          </button>
        </header>

        <div
          ref="messagesPanel"
          class="message-stream"
          role="log"
          aria-live="polite"
          aria-relevant="additions"
        >
          <LoadingBlock v-if="messagesLoading" message="正在加载问答记录…" />

          <ErrorNotice
            v-else-if="messagesError"
            :message="messageOf(messagesError)"
            :request-id="requestIdOf(messagesError)"
            @retry="loadMessages(false)"
          />

          <template v-else>
            <EmptyState
              v-if="messages.length === 0"
              title="开始提问"
              description="输入关于课程资料的问题。首次发送会自动创建会话；系统只依据可核验的 PDF 证据作答。"
            />

            <ol v-else class="message-list">
              <li v-for="message in messages" :key="message.message_id">
                <article
                  v-if="message.role === 'user'"
                  class="message message-user"
                >
                  <div class="message-head">
                    <span class="message-author">你</span>
                    <time class="message-time">{{ formatDateTime(message.created_at) }}</time>
                  </div>
                  <p class="message-content">{{ message.content }}</p>
                </article>

                <article
                  v-else
                  class="message message-assistant"
                  :class="{
                    'is-refused': message.state === 'refused',
                    'is-failed': message.state === 'failed',
                  }"
                >
                  <div class="message-head">
                    <span class="message-author">课程问答</span>
                    <StatusBadge
                      v-if="message.state"
                      :label="messageStateMeta(message.state).label"
                      :tone="messageStateMeta(message.state).tone"
                    />
                    <time class="message-time">{{ formatDateTime(message.created_at) }}</time>
                  </div>

                  <p class="message-content">{{ message.content }}</p>

                  <div
                    v-if="message.state === 'refused' && message.missing_information"
                    class="missing-info"
                  >
                    <p class="missing-info-title">缺失信息</p>
                    <p>{{ message.missing_information }}</p>
                  </div>

                  <div v-if="message.state === 'failed'" class="failure-box">
                    <p>
                      本次生成失败<template v-if="message.error_code">（错误码
                        <code>{{ message.error_code }}</code>）</template
                      >。
                    </p>
                    <p class="field-hint">可以修改问题后重新发送；已保存的历史记录仍会保留。</p>
                    <button
                      v-if="lastUserQuestionFor(message)"
                      class="btn btn-secondary btn-sm"
                      type="button"
                      @click="retryFrom(message)"
                    >
                      把问题放回输入框
                    </button>
                  </div>

                  <div
                    v-if="message.citations.length > 0"
                    class="citation-list"
                    aria-label="引用证据"
                  >
                    <span class="citation-list-label">引用：</span>
                    <button
                      v-for="citation in message.citations"
                      :key="citation.citation_id"
                      class="citation-chip"
                      type="button"
                      :aria-label="`查看引用 ${citation.label}，${citation.document_title} 第 ${citation.page_no} 页`"
                      @click="openCitation(citation)"
                    >
                      {{ citation.label }}
                    </button>
                  </div>

                  <div class="message-foot">
                    <span>耗时 {{ formatDuration(message.elapsed_ms) }}</span>
                    <span v-if="message.index_id">索引 {{ shortId(message.index_id) }}</span>
                    <span v-if="message.redacted" class="text-danger">内容已按权限变化隐藏</span>
                  </div>

                  <div v-if="message.state === 'answered'" class="feedback-row">
                    <span v-if="feedbackDone[message.message_id]" class="feedback-done">
                      已记录反馈，感谢。
                    </span>
                    <template v-else>
                      <span class="feedback-question">这条回答有帮助吗？</span>
                      <button
                        class="btn btn-ghost btn-sm"
                        type="button"
                        :disabled="feedbackBusy === message.message_id"
                        @click="submitFeedback(message, 'helpful')"
                      >
                        有帮助
                      </button>
                      <button
                        class="btn btn-ghost btn-sm"
                        type="button"
                        :disabled="feedbackBusy === message.message_id"
                        @click="toggleProblem(message)"
                      >
                        有问题
                      </button>
                    </template>
                  </div>

                  <ErrorNotice
                    v-if="
                      feedbackError && feedbackErrorFor === message.message_id
                    "
                    :message="messageOf(feedbackError)"
                    :request-id="requestIdOf(feedbackError)"
                    :retryable="false"
                  />

                  <div
                    v-if="feedbackOpenFor === message.message_id"
                    class="feedback-panel"
                  >
                    <div class="field">
                      <label class="field-label" :for="`feedback-reason-${message.message_id}`">
                        问题类型
                      </label>
                      <select
                        :id="`feedback-reason-${message.message_id}`"
                        v-model="feedbackReason"
                        class="select"
                      >
                        <option
                          v-for="reason in FEEDBACK_REASONS"
                          :key="reason"
                          :value="reason"
                        >
                          {{ reasonLabel(reason) }}
                        </option>
                      </select>
                    </div>
                    <div class="field">
                      <label class="field-label" :for="`feedback-comment-${message.message_id}`">
                        补充说明（可选）
                      </label>
                      <textarea
                        :id="`feedback-comment-${message.message_id}`"
                        v-model="feedbackComment"
                        class="textarea"
                        rows="3"
                        maxlength="2000"
                        placeholder="例如：引用页码与回答内容不一致"
                      ></textarea>
                    </div>
                    <div class="form-actions">
                      <button
                        class="btn btn-secondary btn-sm"
                        type="button"
                        :disabled="feedbackBusy === message.message_id"
                        @click="feedbackOpenFor = null"
                      >
                        取消
                      </button>
                      <button
                        class="btn btn-primary btn-sm"
                        type="button"
                        :disabled="feedbackBusy === message.message_id"
                        @click="submitFeedback(message, 'problem')"
                      >
                        {{ feedbackBusy === message.message_id ? '提交中…' : '提交反馈' }}
                      </button>
                    </div>
                  </div>
                </article>
              </li>
            </ol>

            <div v-if="sending" class="pending-answer" role="status">
              <span class="spinner" aria-hidden="true"></span>
              <span>正在检索课程资料并生成带引用的回答…</span>
            </div>
          </template>
        </div>

        <p v-if="course.active_index_id === null" class="notice notice-warning">
          该课程还没有已发布的资料索引，提问会被拒绝。请等待教师在“索引与任务”中构建并发布索引。
        </p>

        <ErrorNotice
          v-if="sendError"
          :message="messageOf(sendError)"
          :request-id="requestIdOf(sendError)"
          retry-label="重新发送"
          @retry="send"
        />

        <form class="composer" @submit.prevent="send">
          <label class="field-label" for="question-input">问题</label>
          <textarea
            id="question-input"
            ref="composerInput"
            v-model="draft"
            class="textarea composer-input"
            rows="3"
            maxlength="1000"
            placeholder="输入关于课程资料的问题，例如：第三范式与 BCNF 的区别是什么？"
            :disabled="sending"
            @keydown.ctrl.enter.prevent="send"
            @keydown.meta.enter.prevent="send"
          ></textarea>
          <div class="composer-foot">
            <span class="field-hint">
              {{ draft.length }} / 1000 字符 · Ctrl + Enter 发送 · 发送会自动生成幂等键
            </span>
            <button
              class="btn btn-primary"
              type="submit"
              :disabled="sending || draft.trim().length === 0"
            >
              {{ sending ? '生成中…' : '发送问题' }}
            </button>
          </div>
          <p v-if="lastQuestion && sendError" class="field-hint">
            上一次问题：{{ lastQuestion }}
          </p>
        </form>
      </section>
    </div>

    <CitationDrawer
      :open="citationOpen"
      :citation-id="citationId"
      @close="citationOpen = false"
    />

    <ConfirmDialog
      :open="deleteTarget !== null"
      title="删除问答会话"
      message="会话将从你的列表中移除（软删除），历史问答记录不会立即物理删除。此操作无法在界面中撤销。"
      confirm-label="删除会话"
      :busy="deleting"
      @cancel="deleteTarget = null"
      @confirm="confirmDelete"
    >
      <ErrorNotice
        v-if="deleteError"
        :message="messageOf(deleteError)"
        :request-id="requestIdOf(deleteError)"
        :retryable="false"
      />
    </ConfirmDialog>
  </div>
</template>
