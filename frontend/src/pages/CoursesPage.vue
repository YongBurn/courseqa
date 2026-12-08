<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { apiFetch } from '../api/client'
import type { Course, CourseListResponse } from '../api/types'
import EmptyState from '../components/EmptyState.vue'
import ErrorNotice from '../components/ErrorNotice.vue'
import LoadingBlock from '../components/LoadingBlock.vue'
import StatusBadge from '../components/StatusBadge.vue'
import { useAuth } from '../stores/auth'
import { messageOf, requestIdOf } from '../utils/errors'
import { formatDate } from '../utils/format'
import { courseRoleLabel, courseRoleTone } from '../utils/labels'

const auth = useAuth()

const courses = ref<Course[]>([])
const loading = ref(true)
const error = ref<unknown>(null)

const isAdmin = computed(() => auth.state.user?.role === 'admin')

async function loadCourses(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const response = await apiFetch<CourseListResponse>('/courses')
    courses.value = response.items
  } catch (caught) {
    error.value = caught
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void loadCourses()
})
</script>

<template>
  <div class="page">
    <div class="page-heading page-heading-row">
      <div>
        <p class="eyebrow">课程空间</p>
        <h1>我的课程</h1>
        <p class="description">
          {{ auth.state.user?.display_name }}，欢迎回来。选择一个课程进入问答、资料与教学管理工作台。
        </p>
      </div>
      <div class="heading-actions">
        <RouterLink v-if="isAdmin" class="btn btn-secondary" to="/admin">
          账号与课程管理
        </RouterLink>
        <RouterLink class="btn btn-ghost" to="/status">系统状态</RouterLink>
      </div>
    </div>

    <p v-if="isAdmin" class="notice notice-info">
      管理员身份<strong>不会自动获得课程内容访问权限</strong>。只有被加入课程成员列表后，才能进入对应课程工作台；
      账号与课程分配请前往“账号与课程管理”。
    </p>

    <LoadingBlock v-if="loading" message="正在加载课程列表…" />

    <ErrorNotice
      v-else-if="error"
      :message="messageOf(error)"
      :request-id="requestIdOf(error)"
      @retry="loadCourses"
    />

    <template v-else>
      <div v-if="courses.length" class="list-summary">
        <span>共 {{ courses.length }} 门课程</span>
        <span class="muted">课程内容仅在成员范围内可见</span>
      </div>

      <ul v-if="courses.length" class="course-grid">
        <li v-for="course in courses" :key="course.id">
          <RouterLink
            class="course-card"
            :to="{ name: 'course', params: { courseId: course.id } }"
          >
            <div class="course-card-head">
              <h2>{{ course.name }}</h2>
              <StatusBadge
                :label="courseRoleLabel(course.role)"
                :tone="courseRoleTone(course.role)"
                :dot="false"
              />
            </div>
            <p class="course-description">
              {{ course.description || '该课程暂无简介。' }}
            </p>
            <div class="course-card-foot">
              <span>创建于 {{ formatDate(course.created_at) }}</span>
              <span class="course-card-enter">进入工作台 →</span>
            </div>
          </RouterLink>
        </li>
      </ul>

      <EmptyState
        v-else
        title="还没有可访问的课程"
        :description="
          isAdmin
            ? '管理员不会自动成为课程成员。请先在“账号与课程管理”中创建课程并指定教师，或请课程教师将你加入成员。'
            : '你还没有被加入任何课程。请联系课程教师将你加入课程成员列表。'
        "
      >
        <RouterLink v-if="isAdmin" class="btn btn-primary" to="/admin">
          前往账号与课程管理
        </RouterLink>
      </EmptyState>
    </template>
  </div>
</template>
