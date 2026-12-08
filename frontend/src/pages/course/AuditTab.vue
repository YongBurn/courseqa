<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { apiFetch } from '../../api/client'
import type { AuditItem, AuditListResponse } from '../../api/types'
import EmptyState from '../../components/EmptyState.vue'
import ErrorNotice from '../../components/ErrorNotice.vue'
import LoadingBlock from '../../components/LoadingBlock.vue'
import { messageOf, requestIdOf } from '../../utils/errors'
import { formatDateTime, shortId } from '../../utils/format'
import { auditActionLabel, auditObjectLabel } from '../../utils/labels'

const props = defineProps<{ courseId: string }>()

const items = ref<AuditItem[]>([])
const loading = ref(true)
const error = ref<unknown>(null)
const limit = ref(50)

async function loadAudit(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const response = await apiFetch<AuditListResponse>(
      `/courses/${props.courseId}/audit?limit=${limit.value}`,
    )
    items.value = response.items
  } catch (caught) {
    error.value = caught
  } finally {
    loading.value = false
  }
}

function detailText(item: AuditItem): string {
  const detail = item.detail ?? {}
  if (Object.keys(detail).length === 0) return '—'
  try {
    return JSON.stringify(detail)
  } catch {
    return '—'
  }
}

onMounted(() => {
  void loadAudit()
})
</script>

<template>
  <div class="audit-tab">
    <div class="tab-heading">
      <div>
        <h2>课程审计</h2>
        <p class="description">
          查看课程范围的关键操作记录：资料、索引、成员、问答会话与反馈处理。记录由服务端脱敏后返回。
        </p>
      </div>
      <div class="heading-actions">
        <div class="field toolbar-field">
          <label class="field-label" for="audit-limit">显示条数</label>
          <select id="audit-limit" v-model.number="limit" class="select" @change="loadAudit">
            <option :value="20">最近 20 条</option>
            <option :value="50">最近 50 条</option>
            <option :value="100">最近 100 条</option>
          </select>
        </div>
        <button class="btn btn-secondary" type="button" @click="loadAudit">刷新</button>
      </div>
    </div>

    <p class="notice notice-info">
      审计记录按时间倒序显示。请求编号（request_id）可用于与服务端日志对照排查，但不会展示内部堆栈或敏感内容。
    </p>

    <LoadingBlock v-if="loading" message="正在加载审计记录…" />

    <ErrorNotice
      v-else-if="error"
      :message="messageOf(error)"
      :request-id="requestIdOf(error)"
      @retry="loadAudit"
    />

    <EmptyState
      v-else-if="items.length === 0"
      title="暂无审计记录"
      description="资料上传、索引发布、成员变更等操作发生后，会记录在这里。"
    />

    <div v-else class="card table-card">
      <div class="table-scroll">
        <table class="data-table audit-table">
          <thead>
            <tr>
              <th scope="col">时间</th>
              <th scope="col">动作</th>
              <th scope="col">对象</th>
              <th scope="col">操作账号</th>
              <th scope="col">请求编号</th>
              <th scope="col">脱敏详情</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.audit_id">
              <td class="nowrap">{{ formatDateTime(item.created_at) }}</td>
              <td>
                <span class="audit-action">{{ auditActionLabel(item.action) }}</span>
                <span v-if="auditActionLabel(item.action) !== item.action" class="field-hint">
                  {{ item.action }}
                </span>
              </td>
              <td>
                <span>{{ auditObjectLabel(item.object_type) }}</span>
                <span v-if="item.object_id" class="field-hint">
                  <code>{{ shortId(item.object_id, 10) }}</code>
                </span>
              </td>
              <td>
                <code v-if="item.user_id">{{ shortId(item.user_id, 10) }}</code>
                <span v-else class="muted">系统</span>
              </td>
              <td>
                <code v-if="item.request_id" class="request-id">{{ item.request_id }}</code>
                <span v-else>—</span>
              </td>
              <td class="cell-wrap">
                <code class="audit-detail">{{ detailText(item) }}</code>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
