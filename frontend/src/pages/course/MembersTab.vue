<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { apiFetch } from '../../api/client'
import type { CourseMember, CourseMemberListResponse, CourseMemberRole } from '../../api/types'
import ConfirmDialog from '../../components/ConfirmDialog.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorNotice from '../../components/ErrorNotice.vue'
import LoadingBlock from '../../components/LoadingBlock.vue'
import StatusBadge from '../../components/StatusBadge.vue'
import { useAuth } from '../../stores/auth'
import { messageOf, requestIdOf } from '../../utils/errors'
import { formatDateTime } from '../../utils/format'
import { courseRoleLabel, courseRoleTone, userRoleLabel, userRoleTone } from '../../utils/labels'

const props = defineProps<{
  courseId: string
  isSystemAdmin: boolean
}>()

const auth = useAuth()

const members = ref<CourseMember[]>([])
const loading = ref(true)
const error = ref<unknown>(null)

const username = ref('')
const role = ref<CourseMemberRole>('student')
const adding = ref(false)
const addError = ref<unknown>(null)
const addNotice = ref('')

const removeTarget = ref<CourseMember | null>(null)
const removing = ref(false)
const removeError = ref<unknown>(null)

const currentUserId = computed(() => auth.state.user?.id ?? null)

async function loadMembers(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const response = await apiFetch<CourseMemberListResponse>(
      `/courses/${props.courseId}/members`,
    )
    members.value = response.items
  } catch (caught) {
    error.value = caught
  } finally {
    loading.value = false
  }
}

async function addMember(): Promise<void> {
  if (adding.value) return
  const account = username.value.trim()
  if (!account) {
    addError.value = new Error('请输入要添加的账号用户名。')
    return
  }
  adding.value = true
  addError.value = null
  addNotice.value = ''
  try {
    await apiFetch<{ member: unknown }>(`/courses/${props.courseId}/members`, {
      method: 'POST',
      body: { username: account, role: role.value },
    })
    addNotice.value = `已将 ${account} 加入课程（${courseRoleLabel(role.value)}）。对方刷新课程列表后即可看到该课程。`
    username.value = ''
    await loadMembers()
  } catch (caught) {
    addError.value = caught
  } finally {
    adding.value = false
  }
}

function isSelf(member: CourseMember): boolean {
  return member.id === currentUserId.value
}

function requestRemove(member: CourseMember): void {
  if (isSelf(member)) return
  removeTarget.value = member
  removeError.value = null
}

async function confirmRemove(): Promise<void> {
  const member = removeTarget.value
  if (!member || removing.value) return
  removing.value = true
  removeError.value = null
  try {
    await apiFetch<{ status: string }>(
      `/courses/${props.courseId}/members/${member.id}`,
      { method: 'DELETE' },
    )
    removeTarget.value = null
    addNotice.value = `已移除成员 ${member.display_name}（@${member.username}）。`
    await loadMembers()
  } catch (caught) {
    removeError.value = caught
  } finally {
    removing.value = false
  }
}

onMounted(() => {
  void loadMembers()
})
</script>

<template>
  <div class="members-tab">
    <div class="tab-heading">
      <div>
        <h2>课程成员</h2>
        <p class="description">
          课程成员是内容访问的唯一边界：非成员看不到课程内容。教师可以添加学生；只有系统管理员可以添加教师。
        </p>
      </div>
    </div>

    <p class="notice notice-info">
      <strong>权限说明：</strong>
      非成员访问课程接口会返回“不存在或无权访问”；管理员身份<strong>不会</strong>自动获得课程内容访问权。
      新成员需要刷新课程列表后才能进入工作台。
    </p>

    <p v-if="addNotice" class="notice notice-success" role="status">{{ addNotice }}</p>

    <section class="card index-section" aria-labelledby="add-member-title">
      <div class="section-heading-row">
        <div>
          <h3 id="add-member-title">添加成员</h3>
          <p class="field-hint">
            {{
              isSystemAdmin
                ? '以用户名添加现有账号。管理员可以添加教师或学生。'
                : '以用户名添加现有账号。课程教师只能添加学生；教师成员需由系统管理员添加。'
            }}
          </p>
        </div>
      </div>

      <form class="inline-form" @submit.prevent="addMember">
        <div class="field inline-field">
          <label class="field-label" for="member-username">账号用户名</label>
          <input
            id="member-username"
            v-model="username"
            class="input"
            type="text"
            maxlength="64"
            autocomplete="off"
            placeholder="例如：student_demo"
            required
          />
        </div>
        <div class="field inline-field">
          <label class="field-label" for="member-role">课程角色</label>
          <select id="member-role" v-model="role" class="select">
            <option value="student">学生</option>
            <option v-if="isSystemAdmin" value="teacher">教师</option>
          </select>
        </div>
        <button class="btn btn-primary" type="submit" :disabled="adding">
          {{ adding ? '添加中…' : '添加成员' }}
        </button>
      </form>

      <p class="field-hint">
        账号必须已存在且处于启用状态；若账号被禁用，会返回“不存在或无权访问”。
      </p>

      <ErrorNotice
        v-if="addError"
        :message="messageOf(addError)"
        :request-id="requestIdOf(addError)"
        :retryable="false"
      />
    </section>

    <section class="card index-section" aria-labelledby="member-list-title">
      <div class="section-heading-row">
        <div>
          <h3 id="member-list-title">成员列表</h3>
          <p class="field-hint">共 {{ members.length }} 名成员。</p>
        </div>
        <button class="btn btn-ghost btn-sm" type="button" @click="loadMembers">
          刷新
        </button>
      </div>

      <LoadingBlock v-if="loading" message="正在加载成员列表…" compact />

      <ErrorNotice
        v-else-if="error"
        :message="messageOf(error)"
        :request-id="requestIdOf(error)"
        @retry="loadMembers"
      />

      <EmptyState
        v-else-if="members.length === 0"
        title="课程还没有成员"
        description="添加课程教师或学生后，他们才能访问课程内容。"
      />

      <div v-else class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th scope="col">成员</th>
              <th scope="col">账号角色</th>
              <th scope="col">课程角色</th>
              <th scope="col">账号状态</th>
              <th scope="col">加入时间</th>
              <th scope="col">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="member in members" :key="member.id">
              <td>
                <span class="member-name">{{ member.display_name }}</span>
                <span class="field-hint">@{{ member.username }}</span>
              </td>
              <td>
                <StatusBadge
                  :label="userRoleLabel(member.role)"
                  :tone="userRoleTone(member.role)"
                  :dot="false"
                />
              </td>
              <td>
                <StatusBadge
                  :label="courseRoleLabel(member.member_role)"
                  :tone="courseRoleTone(member.member_role)"
                  :dot="false"
                />
              </td>
              <td>
                <StatusBadge
                  :label="member.is_active ? '启用' : '已禁用'"
                  :tone="member.is_active ? 'success' : 'danger'"
                />
              </td>
              <td>{{ formatDateTime(member.joined_at) }}</td>
              <td class="table-actions">
                <span v-if="isSelf(member)" class="field-hint">当前账号</span>
                <button
                  v-else
                  class="btn btn-danger btn-sm"
                  type="button"
                  @click="requestRemove(member)"
                >
                  移除
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <ConfirmDialog
      :open="removeTarget !== null"
      title="移除课程成员"
      :message="
        removeTarget
          ? `确定将 ${removeTarget.display_name}（@${removeTarget.username}）移出课程吗？对方将立即失去课程内容访问权限。课程至少需要保留一名负责教师。`
          : ''
      "
      confirm-label="移除成员"
      :busy="removing"
      @cancel="removeTarget = null"
      @confirm="confirmRemove"
    >
      <ErrorNotice
        v-if="removeError"
        :message="messageOf(removeError)"
        :request-id="requestIdOf(removeError)"
        :retryable="false"
      />
    </ConfirmDialog>
  </div>
</template>
