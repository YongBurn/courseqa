<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { apiFetch } from '../api/client'
import type {
  AdminCourseResponse,
  AdminUserListResponse,
  AdminUserResponse,
  User,
  UserRole,
} from '../api/types'
import EmptyState from '../components/EmptyState.vue'
import ErrorNotice from '../components/ErrorNotice.vue'
import LoadingBlock from '../components/LoadingBlock.vue'
import ModalDialog from '../components/ModalDialog.vue'
import StatusBadge from '../components/StatusBadge.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import { useAuth } from '../stores/auth'
import { messageOf, requestIdOf } from '../utils/errors'
import { userRoleLabel, userRoleTone } from '../utils/labels'

const auth = useAuth()

const users = ref<User[]>([])
const usersLoading = ref(true)
const usersError = ref<unknown>(null)
const query = ref('')
const teachers = ref<User[]>([])
const teachersLoading = ref(false)
const teachersError = ref<unknown>(null)

const actionError = ref<unknown>(null)
const actionNotice = ref('')
const busyUserId = ref<string | null>(null)

const disableTarget = ref<User | null>(null)
const disabling = ref(false)
const disableError = ref<unknown>(null)

const resetTarget = ref<User | null>(null)
const newPassword = ref('')
const resetting = ref(false)
const resetError = ref<unknown>(null)
const resetNotice = ref('')

const createForm = reactive({
  username: '',
  password: '',
  display_name: '',
  role: 'student' as string,
})
const creatingUser = ref(false)
const createUserError = ref<unknown>(null)
const createUserNotice = ref('')

const courseForm = reactive({
  name: '',
  description: '',
  teacher_id: '',
})
const creatingCourse = ref(false)
const courseError = ref<unknown>(null)
const courseNotice = ref('')

const teacherOptions = computed(() =>
  teachers.value.filter((user) => user.role === 'teacher' && user.is_active),
)

let searchTimer: ReturnType<typeof setTimeout> | null = null
let usersToken = 0

function isSelf(user: User): boolean {
  return user.id === auth.state.user?.id
}

function replaceUser(updated: User): void {
  const userIndex = users.value.findIndex((item) => item.id === updated.id)
  if (userIndex >= 0) users.value[userIndex] = updated
  const teacherIndex = teachers.value.findIndex((item) => item.id === updated.id)
  if (teacherIndex >= 0) teachers.value[teacherIndex] = updated
}

async function loadUsers(): Promise<void> {
  usersToken += 1
  const token = usersToken
  usersLoading.value = true
  usersError.value = null
  const search = query.value.trim()
  const suffix = search ? `?q=${encodeURIComponent(search)}` : ''
  try {
    const response = await apiFetch<AdminUserListResponse>(`/admin/users${suffix}`)
    if (token !== usersToken) return
    users.value = response.items
  } catch (caught) {
    if (token !== usersToken) return
    usersError.value = caught
  } finally {
    if (token === usersToken) usersLoading.value = false
  }
}

async function loadTeachers(): Promise<void> {
  teachersLoading.value = true
  teachersError.value = null
  try {
    const response = await apiFetch<AdminUserListResponse>('/admin/users')
    teachers.value = response.items
  } catch (caught) {
    teachersError.value = caught
  } finally {
    teachersLoading.value = false
  }
}

function scheduleSearch(): void {
  if (searchTimer !== null) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    void loadUsers()
  }, 300)
}

watch(query, scheduleSearch)

async function createUser(): Promise<void> {
  if (creatingUser.value) return
  const username = createForm.username.trim()
  const displayName = createForm.display_name.trim()
  if (username.length < 3 || !/^[A-Za-z0-9_.-]+$/.test(username)) {
    createUserError.value = new Error(
      '用户名需为 3–64 位字母、数字、下划线、点或短横线。',
    )
    return
  }
  if (createForm.password.length < 10) {
    createUserError.value = new Error('密码至少需要 10 个字符。')
    return
  }
  if (!displayName) {
    createUserError.value = new Error('请填写显示姓名。')
    return
  }
  creatingUser.value = true
  createUserError.value = null
  createUserNotice.value = ''
  try {
    const response = await apiFetch<AdminUserResponse>('/admin/users', {
      method: 'POST',
      body: {
        username,
        password: createForm.password,
        display_name: displayName,
        role: createForm.role as UserRole,
      },
    })
    createUserNotice.value = `账号 ${response.user.username}（${userRoleLabel(response.user.role)}）已创建。`
    createForm.username = ''
    createForm.password = ''
    createForm.display_name = ''
    createForm.role = 'student'
    await Promise.all([loadUsers(), loadTeachers()])
  } catch (caught) {
    createUserError.value = caught
  } finally {
    creatingUser.value = false
  }
}

function openDisable(user: User): void {
  if (isSelf(user)) return
  disableTarget.value = user
  disableError.value = null
}

function cancelDisable(): void {
  if (!disabling.value) disableTarget.value = null
}

async function confirmDisable(): Promise<void> {
  const user = disableTarget.value
  if (!user || disabling.value) return
  disabling.value = true
  disableError.value = null
  actionError.value = null
  try {
    const response = await apiFetch<AdminUserResponse>(`/admin/users/${user.id}`, {
      method: 'PATCH',
      body: { is_active: false },
    })
    replaceUser(response.user)
    disableTarget.value = null
    actionNotice.value = `已禁用账号 ${response.user.username}，该账号的登录会话已立即失效。`
    await loadTeachers()
  } catch (caught) {
    disableError.value = caught
  } finally {
    disabling.value = false
  }
}

async function enableUser(user: User): Promise<void> {
  if (busyUserId.value) return
  busyUserId.value = user.id
  actionError.value = null
  actionNotice.value = ''
  try {
    const response = await apiFetch<AdminUserResponse>(`/admin/users/${user.id}`, {
      method: 'PATCH',
      body: { is_active: true },
    })
    replaceUser(response.user)
    actionNotice.value = `已启用账号 ${response.user.username}。`
    await loadTeachers()
  } catch (caught) {
    actionError.value = caught
  } finally {
    busyUserId.value = null
  }
}

function openReset(user: User): void {
  resetTarget.value = user
  newPassword.value = ''
  resetError.value = null
  resetNotice.value = ''
}

function closeReset(): void {
  if (!resetting.value) resetTarget.value = null
}

async function confirmReset(): Promise<void> {
  const user = resetTarget.value
  if (!user || resetting.value) return
  if (newPassword.value.length < 10) {
    resetError.value = new Error('新密码至少需要 10 个字符。')
    return
  }
  resetting.value = true
  resetError.value = null
  try {
    await apiFetch<{ status: string }>(`/admin/users/${user.id}/password`, {
      method: 'POST',
      body: { password: newPassword.value },
    })
    resetTarget.value = null
    newPassword.value = ''
    resetNotice.value = `已重置 ${user.display_name}（@${user.username}）的密码，该账号所有登录会话已失效。请通过安全渠道告知新密码。`
  } catch (caught) {
    resetError.value = caught
  } finally {
    resetting.value = false
  }
}

async function createCourse(): Promise<void> {
  if (creatingCourse.value) return
  const name = courseForm.name.trim()
  if (!name) {
    courseError.value = new Error('请填写课程名称。')
    return
  }
  if (!courseForm.teacher_id) {
    courseError.value = new Error('请选择一名负责教师。')
    return
  }
  creatingCourse.value = true
  courseError.value = null
  courseNotice.value = ''
  try {
    const response = await apiFetch<AdminCourseResponse>('/admin/courses', {
      method: 'POST',
      body: {
        name,
        description: courseForm.description.trim(),
        teacher_id: courseForm.teacher_id,
      },
    })
    courseNotice.value = `课程“${response.course.name}”已创建，并已将该教师加入课程成员。管理员不会自动成为课程成员。`
    courseForm.name = ''
    courseForm.description = ''
    courseForm.teacher_id = ''
  } catch (caught) {
    courseError.value = caught
  } finally {
    creatingCourse.value = false
  }
}

onMounted(() => {
  void loadUsers()
  void loadTeachers()
})

onBeforeUnmount(() => {
  if (searchTimer !== null) clearTimeout(searchTimer)
})
</script>

<template>
  <div class="page admin-page">
    <div class="page-heading page-heading-row">
      <div>
        <p class="eyebrow">系统管理</p>
        <h1>账号与课程管理</h1>
        <p class="description">
          创建与启停账号、重置密码，并为课程指定负责教师。仅管理员可访问本页。
        </p>
      </div>
      <div class="heading-actions">
        <RouterLink class="btn btn-secondary" to="/courses">返回我的课程</RouterLink>
        <RouterLink class="btn btn-ghost" to="/status">系统状态</RouterLink>
      </div>
    </div>

    <p class="notice notice-warning">
      <strong>权限边界：</strong>
      管理员身份不自动授予课程内容访问权限。只有被加入课程成员列表后，才能进入课程工作台查看问答、资料与审计内容。
    </p>

    <p v-if="actionNotice" class="notice notice-success" role="status">{{ actionNotice }}</p>
    <p v-if="resetNotice" class="notice notice-success" role="status">{{ resetNotice }}</p>

    <ErrorNotice
      v-if="actionError"
      :message="messageOf(actionError)"
      :request-id="requestIdOf(actionError)"
      :retryable="false"
    />

    <div class="admin-grid">
      <section class="card admin-section" aria-labelledby="admin-users-title">
        <div class="section-heading-row">
          <div>
            <h2 id="admin-users-title">账号列表</h2>
            <p class="field-hint">最多返回 50 个匹配账号；请使用搜索缩小范围。</p>
          </div>
          <span class="muted">{{ users.length }} 个账号</span>
        </div>

        <form class="search-form" @submit.prevent="loadUsers">
          <label class="sr-only" for="admin-user-search">搜索账号</label>
          <input
            id="admin-user-search"
            v-model="query"
            class="input"
            type="search"
            placeholder="按用户名或显示姓名搜索"
            autocomplete="off"
          />
          <button class="btn btn-secondary" type="submit" :disabled="usersLoading">
            搜索
          </button>
        </form>

        <LoadingBlock v-if="usersLoading" message="正在加载账号…" compact />

        <ErrorNotice
          v-else-if="usersError"
          :message="messageOf(usersError)"
          :request-id="requestIdOf(usersError)"
          @retry="loadUsers"
        />

        <EmptyState
          v-else-if="users.length === 0"
          title="没有匹配的账号"
          description="尝试其他搜索词，或在右侧创建新账号。"
        />

        <div v-else class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th scope="col">账号</th>
                <th scope="col">角色</th>
                <th scope="col">状态</th>
                <th scope="col">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="user in users" :key="user.id">
                <td>
                  <span class="member-name">{{ user.display_name }}</span>
                  <span class="field-hint">@{{ user.username }}</span>
                </td>
                <td>
                  <StatusBadge
                    :label="userRoleLabel(user.role)"
                    :tone="userRoleTone(user.role)"
                    :dot="false"
                  />
                </td>
                <td>
                  <StatusBadge
                    :label="user.is_active ? '启用' : '已禁用'"
                    :tone="user.is_active ? 'success' : 'danger'"
                  />
                </td>
                <td class="table-actions">
                  <span v-if="isSelf(user)" class="field-hint">当前账号</span>
                  <button
                    v-else-if="user.is_active"
                    class="btn btn-danger btn-sm"
                    type="button"
                    :disabled="busyUserId === user.id"
                    @click="openDisable(user)"
                  >
                    禁用
                  </button>
                  <button
                    v-else
                    class="btn btn-secondary btn-sm"
                    type="button"
                    :disabled="busyUserId === user.id"
                    @click="enableUser(user)"
                  >
                    {{ busyUserId === user.id ? '处理中…' : '启用' }}
                  </button>
                  <button
                    class="btn btn-ghost btn-sm"
                    type="button"
                    @click="openReset(user)"
                  >
                    重置密码
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="card admin-section" aria-labelledby="admin-create-user-title">
        <div class="section-heading-row">
          <div>
            <h2 id="admin-create-user-title">创建账号</h2>
            <p class="field-hint">密码至少 10 个字符；账号创建后立即可用。</p>
          </div>
        </div>

        <form class="form-grid" @submit.prevent="createUser">
          <div class="field">
            <label class="field-label" for="new-user-username">用户名</label>
            <input
              id="new-user-username"
              v-model="createForm.username"
              class="input"
              type="text"
              minlength="3"
              maxlength="64"
              pattern="[A-Za-z0-9_.-]+"
              autocomplete="off"
              required
              placeholder="例如：student_2026"
            />
            <p class="field-hint">3–64 位字母、数字、下划线、点或短横线。</p>
          </div>

          <div class="field">
            <label class="field-label" for="new-user-display-name">显示姓名</label>
            <input
              id="new-user-display-name"
              v-model="createForm.display_name"
              class="input"
              type="text"
              maxlength="64"
              required
              placeholder="例如：张同学"
            />
          </div>

          <div class="field">
            <label class="field-label" for="new-user-password">初始密码</label>
            <input
              id="new-user-password"
              v-model="createForm.password"
              class="input"
              type="password"
              minlength="10"
              maxlength="256"
              autocomplete="new-password"
              required
              placeholder="至少 10 个字符"
            />
          </div>

          <div class="field">
            <label class="field-label" for="new-user-role">系统角色</label>
            <select id="new-user-role" v-model="createForm.role" class="select">
              <option value="student">学生</option>
              <option value="teacher">教师</option>
              <option value="admin">管理员</option>
            </select>
          </div>

          <p v-if="createUserNotice" class="notice notice-success" role="status">
            {{ createUserNotice }}
          </p>

          <ErrorNotice
            v-if="createUserError"
            :message="messageOf(createUserError)"
            :request-id="requestIdOf(createUserError)"
            :retryable="false"
          />

          <button class="btn btn-primary" type="submit" :disabled="creatingUser">
            {{ creatingUser ? '创建中…' : '创建账号' }}
          </button>
        </form>
      </section>
    </div>

    <section class="card admin-section" aria-labelledby="admin-create-course-title">
      <div class="section-heading-row">
        <div>
          <h2 id="admin-create-course-title">创建课程</h2>
          <p class="field-hint">
            课程必须指定一名负责教师；创建后该教师会成为课程成员。管理员不会自动成为成员。
          </p>
        </div>
      </div>

      <LoadingBlock v-if="teachersLoading" message="正在加载教师账号…" compact />

      <ErrorNotice
        v-else-if="teachersError"
        :message="messageOf(teachersError)"
        :request-id="requestIdOf(teachersError)"
        @retry="loadTeachers"
      />

      <template v-else>
        <p v-if="teacherOptions.length === 0" class="notice notice-warning">
          当前没有启用状态的教师账号。请先在“创建账号”中创建教师账号，再创建课程。
        </p>

        <form class="form-grid" @submit.prevent="createCourse">
          <div class="field">
            <label class="field-label" for="new-course-name">课程名称</label>
            <input
              id="new-course-name"
              v-model="courseForm.name"
              class="input"
              type="text"
              maxlength="128"
              required
              placeholder="例如：数据库原理"
            />
          </div>

          <div class="field">
            <label class="field-label" for="new-course-description">课程简介</label>
            <textarea
              id="new-course-description"
              v-model="courseForm.description"
              class="textarea"
              rows="3"
              maxlength="2000"
              placeholder="课程范围、适用对象等（可选）"
            ></textarea>
          </div>

          <div class="field">
            <label class="field-label" for="new-course-teacher">负责教师</label>
            <select
              id="new-course-teacher"
              v-model="courseForm.teacher_id"
              class="select"
              required
              :disabled="teacherOptions.length === 0"
            >
              <option value="">请选择教师账号</option>
              <option v-for="teacher in teacherOptions" :key="teacher.id" :value="teacher.id">
                {{ teacher.display_name }}（@{{ teacher.username }}）
              </option>
            </select>
            <p class="field-hint">
              教师下拉来自账号列表（最多 50 个账号）；如教师较多，请先在账号列表中确认。
            </p>
          </div>

          <p v-if="courseNotice" class="notice notice-success" role="status">
            {{ courseNotice }}
          </p>

          <ErrorNotice
            v-if="courseError"
            :message="messageOf(courseError)"
            :request-id="requestIdOf(courseError)"
            :retryable="false"
          />

          <button
            class="btn btn-primary"
            type="submit"
            :disabled="creatingCourse || teacherOptions.length === 0"
          >
            {{ creatingCourse ? '创建中…' : '创建课程' }}
          </button>
        </form>
      </template>
    </section>

    <ConfirmDialog
      :open="disableTarget !== null"
      title="禁用账号"
      :message="
        disableTarget
          ? `确定禁用 ${disableTarget.display_name}（@${disableTarget.username}）吗？该账号的所有登录会话会立即失效，且无法再登录。`
          : ''
      "
      confirm-label="确认禁用"
      :busy="disabling"
      @cancel="cancelDisable"
      @confirm="confirmDisable"
    >
      <ErrorNotice
        v-if="disableError"
        :message="messageOf(disableError)"
        :request-id="requestIdOf(disableError)"
        :retryable="false"
      />
    </ConfirmDialog>

    <ModalDialog
      :open="resetTarget !== null"
      title="重置密码"
      size="sm"
      :dismissible="!resetting"
      @close="closeReset"
    >
      <form v-if="resetTarget" class="form-grid" @submit.prevent="confirmReset">
        <p>
          将重置
          <strong>{{ resetTarget.display_name }}（@{{ resetTarget.username }}）</strong>
          的登录密码。
        </p>
        <div class="field">
          <label class="field-label" for="reset-password">新密码</label>
          <input
            id="reset-password"
            v-model="newPassword"
            class="input"
            type="password"
            minlength="10"
            maxlength="256"
            autocomplete="new-password"
            required
            placeholder="至少 10 个字符"
          />
          <p class="field-hint">重置后该账号所有登录会话立即失效；请通过安全渠道告知新密码。</p>
        </div>

        <ErrorNotice
          v-if="resetError"
          :message="messageOf(resetError)"
          :request-id="requestIdOf(resetError)"
          :retryable="false"
        />

        <div class="form-actions">
          <button
            class="btn btn-secondary"
            type="button"
            :disabled="resetting"
            @click="closeReset"
          >
            取消
          </button>
          <button class="btn btn-primary" type="submit" :disabled="resetting">
            {{ resetting ? '重置中…' : '确认重置' }}
          </button>
        </div>
      </form>
    </ModalDialog>
  </div>
</template>
