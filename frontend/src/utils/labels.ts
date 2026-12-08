/** 状态与枚举的中文文字标签。界面必须显示文字，不能只依赖颜色。 */

export type Tone = 'neutral' | 'success' | 'warning' | 'danger' | 'info'

export interface StatusMeta {
  label: string
  tone: Tone
}

function meta(label: string, tone: Tone): StatusMeta {
  return { label, tone }
}

export function userRoleLabel(role: string | null | undefined): string {
  if (role === 'admin') return '管理员'
  if (role === 'teacher') return '教师'
  if (role === 'student') return '学生'
  return '未知角色'
}

export function userRoleTone(role: string | null | undefined): Tone {
  if (role === 'admin') return 'warning'
  if (role === 'teacher') return 'info'
  return 'neutral'
}

export function courseRoleLabel(role: string | null | undefined): string {
  if (role === 'teacher') return '课程教师'
  if (role === 'student') return '课程学生'
  return '非课程成员'
}

export function courseRoleTone(role: string | null | undefined): Tone {
  if (role === 'teacher') return 'info'
  if (role === 'student') return 'neutral'
  return 'warning'
}

export function documentStatusMeta(status: string): StatusMeta {
  if (status === 'active') return meta('有效', 'success')
  if (status === 'revoked') return meta('已撤销', 'danger')
  return meta(status, 'neutral')
}

export function versionStatusMeta(status: string): StatusMeta {
  switch (status) {
    case 'uploaded':
      return meta('已上传，待解析', 'info')
    case 'processing':
      return meta('解析中', 'warning')
    case 'ready':
      return meta('已就绪', 'success')
    case 'failed':
      return meta('解析失败', 'danger')
    case 'revoked':
      return meta('已撤销', 'danger')
    default:
      return meta(status, 'neutral')
  }
}

export function jobStatusMeta(status: string): StatusMeta {
  switch (status) {
    case 'queued':
      return meta('排队中', 'info')
    case 'running':
      return meta('处理中', 'warning')
    case 'succeeded':
      return meta('已成功', 'success')
    case 'failed':
      return meta('已失败', 'danger')
    case 'cancelled':
      return meta('已取消', 'neutral')
    default:
      return meta(status, 'neutral')
  }
}

export function jobTypeLabel(type: string): string {
  if (type === 'document_import') return 'PDF 导入解析'
  if (type === 'index_build') return '索引构建'
  return type
}

export function indexStatusMeta(status: string): StatusMeta {
  switch (status) {
    case 'building':
      return meta('构建中', 'warning')
    case 'ready':
      return meta('构建完成，待发布', 'success')
    case 'failed':
      return meta('构建失败', 'danger')
    case 'published':
      return meta('已发布', 'success')
    case 'superseded':
      return meta('已被新索引替换', 'neutral')
    default:
      return meta(status, 'neutral')
  }
}

export function messageStateMeta(state: string | null | undefined): StatusMeta {
  switch (state) {
    case 'answered':
      return meta('已回答', 'success')
    case 'refused':
      return meta('拒答：证据不足', 'warning')
    case 'failed':
      return meta('生成失败', 'danger')
    default:
      return meta('处理中', 'info')
  }
}

export function ratingLabel(rating: string): string {
  if (rating === 'helpful') return '有帮助'
  if (rating === 'problem') return '有问题'
  return rating
}

export function ratingTone(rating: string): Tone {
  return rating === 'helpful' ? 'success' : 'danger'
}

export function reasonLabel(reason: string): string {
  switch (reason) {
    case 'incorrect_answer':
      return '答案内容有误'
    case 'missing_evidence':
      return '缺少证据'
    case 'citation_unsupported':
      return '引用不能支持答案'
    case 'hard_to_understand':
      return '表述难以理解'
    case 'other':
      return '其他原因'
    default:
      return reason
  }
}

export function feedbackStatusMeta(status: string): StatusMeta {
  switch (status) {
    case 'open':
      return meta('待处理', 'warning')
    case 'processing':
      return meta('处理中', 'info')
    case 'resolved':
      return meta('已解决', 'success')
    default:
      return meta(status, 'neutral')
  }
}

export function auditActionLabel(action: string): string {
  switch (action) {
    case 'login_succeeded':
      return '登录成功'
    case 'login_failed':
      return '登录失败'
    case 'logout':
      return '退出登录'
    case 'user_created':
      return '创建账号'
    case 'user_status_changed':
      return '账号状态变更'
    case 'password_reset':
      return '重置密码'
    case 'course_created':
      return '创建课程'
    case 'member_added':
      return '添加课程成员'
    case 'member_removed':
      return '移除课程成员'
    case 'document_created':
      return '登记资料'
    case 'version_uploaded':
      return '上传资料版本'
    case 'document_revoked':
      return '撤销资料'
    case 'index_created':
      return '创建索引构建'
    case 'index_published':
      return '发布索引'
    case 'qa_session_deleted':
      return '删除问答会话'
    case 'feedback_submitted':
      return '提交反馈'
    case 'feedback_status_changed':
      return '反馈状态变更'
    case 'job_retried':
      return '重试任务'
    case 'external_processing_blocked':
      return '外部处理被阻止'
    default:
      return action
  }
}

export function auditObjectLabel(type: string | null | undefined): string {
  switch (type) {
    case 'auth_session':
      return '登录会话'
    case 'user':
      return '账号'
    case 'course':
      return '课程'
    case 'document':
      return '资料'
    case 'document_version':
      return '资料版本'
    case 'index':
      return '索引'
    case 'qa_session':
      return '问答会话'
    case 'feedback':
      return '反馈'
    case 'job':
      return '后台任务'
    case null:
    case undefined:
    case '':
      return '—'
    default:
      return type
  }
}

export function environmentLabel(environment: string): string {
  if (environment === 'development') return '开发环境'
  if (environment === 'test') return '测试环境'
  if (environment === 'production') return '生产环境'
  return environment
}

export function vectorModeLabel(mode: string): string {
  if (mode === 'pgvector') return 'pgvector 精确余弦检索'
  if (mode === 'array') return 'float8[] 应用层精确余弦检索'
  return mode
}
