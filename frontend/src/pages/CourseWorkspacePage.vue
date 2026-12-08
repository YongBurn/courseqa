<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { apiFetch } from '../api/client'
import type { Course, CourseDetailResponse } from '../api/types'
import EmptyState from '../components/EmptyState.vue'
import ErrorNotice from '../components/ErrorNotice.vue'
import LoadingBlock from '../components/LoadingBlock.vue'
import StatusBadge from '../components/StatusBadge.vue'
import AuditTab from './course/AuditTab.vue'
import DocumentsTab from './course/DocumentsTab.vue'
import FeedbackTab from './course/FeedbackTab.vue'
import IndexTab from './course/IndexTab.vue'
import MembersTab from './course/MembersTab.vue'
import QaTab from './course/QaTab.vue'
import { useAuth } from '../stores/auth'
import { messageOf, requestIdOf } from '../utils/errors'
import { courseRoleLabel, courseRoleTone } from '../utils/labels'

interface TabDefinition {
  key: string
  label: string
  teacherOnly?: boolean
}

const auth = useAuth()
const route = useRoute()

const course = ref<Course | null>(null)
const loading = ref(true)
const error = ref<unknown>(null)

const courseId = computed(() => String(route.params.courseId ?? ''))
const isSystemAdmin = computed(() => auth.state.user?.role === 'admin')
const isTeacher = computed(() => course.value?.role === 'teacher')

const tabs = computed<TabDefinition[]>(() => {
  const base: TabDefinition[] = [
    { key: 'qa', label: '问答' },
    { key: 'documents', label: '资料' },
  ]
  if (isTeacher.value) {
    base.push(
      { key: 'indexes', label: '索引与任务', teacherOnly: true },
      { key: 'members', label: '成员', teacherOnly: true },
      { key: 'feedback', label: '反馈', teacherOnly: true },
      { key: 'audit', label: '审计', teacherOnly: true },
    )
  }
  return base
})

const activeTab = computed(() => {
  const requested = typeof route.query.tab === 'string' ? route.query.tab : 'qa'
  return tabs.value.some((tab) => tab.key === requested) ? requested : 'qa'
})

async function loadCourse(silent = false): Promise<void> {
  if (!silent) loading.value = true
  error.value = null
  try {
    const response = await apiFetch<CourseDetailResponse>(`/courses/${courseId.value}`)
    course.value = response.course
  } catch (caught) {
    error.value = caught
  } finally {
    loading.value = false
  }
}

function handleCourseUpdated(): void {
  void loadCourse(true)
}

watch(courseId, (value, previous) => {
  if (value === previous) return
  course.value = null
  void loadCourse()
})

onMounted(() => {
  void loadCourse()
})
</script>

<template>
  <div class="page workspace-page">
    <RouterLink class="back-link" to="/courses">← 返回课程列表</RouterLink>

    <LoadingBlock v-if="loading" message="正在加载课程工作台…" />

    <template v-else-if="course">
      <header class="workspace-head">
        <div>
          <p class="eyebrow">课程工作台</p>
          <h1>{{ course.name }}</h1>
          <p class="description">
            {{ course.description || '该课程暂无简介。' }}
          </p>
          <div class="workspace-badges">
            <StatusBadge
              :label="courseRoleLabel(course.role)"
              :tone="courseRoleTone(course.role)"
              :dot="false"
            />
            <StatusBadge
              :label="course.active_index_id ? '已发布活跃索引' : '尚未发布索引'"
              :tone="course.active_index_id ? 'success' : 'warning'"
            />
          </div>
        </div>
      </header>

      <nav class="workspace-tabs" aria-label="课程功能">
        <RouterLink
          v-for="tab in tabs"
          :key="tab.key"
          class="tab-link"
          :to="{ name: 'course', params: { courseId: course.id }, query: { tab: tab.key } }"
          :aria-current="activeTab === tab.key ? 'page' : undefined"
        >
          {{ tab.label }}
          <span v-if="tab.teacherOnly" class="tab-teacher-mark">教师</span>
        </RouterLink>
      </nav>

      <ErrorNotice
        v-if="error"
        class="workspace-refresh-error"
        :message="messageOf(error)"
        :request-id="requestIdOf(error)"
        @retry="loadCourse(true)"
      />

      <section class="tab-panel" role="region" :aria-label="`${course.name} 功能内容`">
        <QaTab v-if="activeTab === 'qa'" :course="course" />
        <DocumentsTab
          v-else-if="activeTab === 'documents'"
          :course="course"
          :role="course.role ?? 'student'"
        />
        <IndexTab
          v-else-if="activeTab === 'indexes'"
          :course="course"
          @course-updated="handleCourseUpdated"
        />
        <MembersTab
          v-else-if="activeTab === 'members'"
          :course-id="course.id"
          :is-system-admin="isSystemAdmin"
        />
        <FeedbackTab v-else-if="activeTab === 'feedback'" :course-id="course.id" />
        <AuditTab v-else-if="activeTab === 'audit'" :course-id="course.id" />
      </section>
    </template>

    <template v-else>
      <ErrorNotice
        :message="error ? messageOf(error) : '课程无法加载。'"
        :request-id="requestIdOf(error)"
        @retry="loadCourse()"
      />
      <div class="notice notice-info">
        只有课程成员可以访问课程内容；非成员会收到“不存在或无权访问”。
        管理员身份不会自动获得课程访问权，需要先被加入课程成员。
      </div>
      <EmptyState
        title="无法进入该课程"
        description="请确认课程仍然启用且你仍是课程成员，或返回课程列表选择其他课程。"
      >
        <RouterLink class="btn btn-primary" to="/courses">返回课程列表</RouterLink>
      </EmptyState>
    </template>
  </div>
</template>
