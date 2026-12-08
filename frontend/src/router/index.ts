import { createRouter, createWebHistory } from 'vue-router'
import AdminPage from '../pages/AdminPage.vue'
import CourseWorkspacePage from '../pages/CourseWorkspacePage.vue'
import CoursesPage from '../pages/CoursesPage.vue'
import ForbiddenPage from '../pages/ForbiddenPage.vue'
import LoginPage from '../pages/LoginPage.vue'
import NotFoundPage from '../pages/NotFoundPage.vue'
import SystemStatusPage from '../pages/SystemStatusPage.vue'
import { useAuth } from '../stores/auth'

declare module 'vue-router' {
  interface RouteMeta {
    requiresAuth?: boolean
    requiresAdmin?: boolean
    guestOnly?: boolean
    title?: string
  }
}

const router = createRouter({
  history: createWebHistory(),
  scrollBehavior(to, from, savedPosition) {
    if (savedPosition) return savedPosition
    if (to.hash) return { el: to.hash, behavior: 'smooth' }
    if (to.path !== from.path) return { top: 0 }
    return false
  },
  routes: [
    { path: '/', redirect: '/courses' },
    {
      path: '/login',
      name: 'login',
      component: LoginPage,
      meta: { guestOnly: true, title: '登录' },
    },
    {
      path: '/courses',
      name: 'courses',
      component: CoursesPage,
      meta: { requiresAuth: true, title: '我的课程' },
    },
    {
      path: '/courses/:courseId',
      name: 'course',
      component: CourseWorkspacePage,
      meta: { requiresAuth: true, title: '课程工作台' },
    },
    {
      path: '/admin',
      name: 'admin',
      component: AdminPage,
      meta: { requiresAuth: true, requiresAdmin: true, title: '账号与课程管理' },
    },
    {
      path: '/status',
      name: 'status',
      component: SystemStatusPage,
      meta: { title: '系统状态' },
    },
    {
      path: '/403',
      name: 'forbidden',
      component: ForbiddenPage,
      meta: { title: '没有访问权限' },
    },
    {
      path: '/404',
      name: 'not-found',
      alias: '/:pathMatch(.*)*',
      component: NotFoundPage,
      meta: { title: '页面不存在' },
    },
  ],
})

function safeNext(value: unknown): string | null {
  if (typeof value !== 'string') return null
  if (!value.startsWith('/') || value.startsWith('//')) return null
  if (value === '/login' || value.startsWith('/login?')) return null
  return value
}

const auth = useAuth()

router.beforeEach(async (to) => {
  await auth.bootstrap()

  if (to.meta.requiresAuth && !auth.state.user) {
    return { name: 'login', query: { next: to.fullPath } }
  }

  if (to.meta.guestOnly && auth.state.user) {
    return safeNext(to.query.next) ?? { name: 'courses' }
  }

  if (to.meta.requiresAdmin && auth.state.user?.role !== 'admin') {
    return { name: 'forbidden' }
  }

  return true
})

const baseTitle = '课程资料混合检索与证据溯源问答系统'

router.afterEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} · ${baseTitle}` : baseTitle
})

export default router
