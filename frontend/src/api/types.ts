/**
 * 与后端 `/api/v1` 响应对应的前端类型。
 * 字段以 backend/src/courseqa/api/serializers.py 与各路由为准。
 */

export type UserRole = 'admin' | 'teacher' | 'student'
export type CourseMemberRole = 'teacher' | 'student'

export interface User {
  id: string
  username: string
  display_name: string
  role: UserRole
  is_active: boolean
}

export interface AuthResponse {
  user: User
  csrf_token: string
}

export interface Course {
  id: string
  name: string
  description: string
  is_enabled: boolean
  active_index_id: string | null
  role: CourseMemberRole | null
  created_at: string | null
}

export interface CourseListResponse {
  items: Course[]
}

export interface CourseDetailResponse {
  course: Course
}

export interface CourseMember extends User {
  member_role: CourseMemberRole
  joined_at: string
}

export interface CourseMemberListResponse {
  items: CourseMember[]
}

export interface AddMemberResponse {
  member: {
    course_id: string
    user_id: string
    role: CourseMemberRole
  }
}

export interface RemoveMemberResponse {
  status: 'removed'
}

export type DocumentStatus = 'active' | 'revoked'

export type VersionStatus = 'uploaded' | 'processing' | 'ready' | 'failed' | 'revoked'

export interface DocumentVersion {
  version_id: string
  document_id: string
  version_no: number
  original_filename: string
  sha256: string
  byte_size: number
  page_count: number | null
  chunk_count: number | null
  status: VersionStatus
  error_code: string | null
  created_at: string | null
  ready_at: string | null
}

export type JobType = 'document_import' | 'index_build'
export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'

export interface Job {
  job_id: string
  job_type: JobType
  status: JobStatus
  attempts: number
  max_attempts: number
  error_code: string | null
  error_message: string | null
  created_at: string | null
  started_at: string | null
  finished_at: string | null
}

export interface DocumentItem {
  document_id: string
  course_id: string
  title: string
  source: string
  external_processing_allowed: boolean
  status: DocumentStatus
  created_at: string | null
  revoked_at: string | null
  version: DocumentVersion | null
  job: Job | null
  /** 仅教师可见 */
  authorization_basis?: string
}

export interface DocumentListResponse {
  items: DocumentItem[]
  active_index_id: string | null
}

export interface CreateDocumentResponse {
  document: DocumentItem
}

export interface UploadVersionResponse {
  version: DocumentVersion
  job: Job | null
  duplicate: boolean
  duplicate_of_version_id: string | null
}

export interface BatchUploadItem {
  file: string
  status: 'accepted' | 'rejected'
  document?: DocumentItem
  version?: DocumentVersion
  job?: Job | null
  duplicate?: boolean
  error?: { code: string; message: string }
}

export interface BatchUploadResponse {
  items: BatchUploadItem[]
  accepted: number
  failed: number
}

export interface VersionWithJob extends DocumentVersion {
  job: Job | null
}

export interface DocumentVersionListResponse {
  items: VersionWithJob[]
}

export interface PreviewPage {
  page_no: number
  char_count: number
  is_empty: boolean
  warning: string | null
  text: string
  normalized_text: string
}

export interface VersionPreviewResponse {
  version: DocumentVersion
  page_count: number
  empty_page_count: number
  page: PreviewPage | null
}

export interface RevokeDocumentResponse {
  status: 'revoked'
  affected_versions: number
}

export type IndexStatus = 'building' | 'ready' | 'failed' | 'published' | 'superseded'

export interface IndexBuild {
  index_id: string
  course_id: string
  status: IndexStatus
  version_ids: string[]
  chunk_count: number | null
  config: Record<string, unknown>
  error_code: string | null
  created_at: string | null
  built_at: string | null
}

export interface IndexListResponse {
  items: IndexBuild[]
}

export interface IndexDetailResponse {
  index: IndexBuild
}

export interface IndexCreateResponse {
  index: IndexBuild
  job: Job | null
}

export interface QaSessionItem {
  session_id: string
  title: string
  created_at: string
  last_message_at: string | null
}

export interface QaSessionListResponse {
  items: QaSessionItem[]
  next_cursor: string | null
}

export interface QaSessionDetailResponse {
  session: {
    session_id: string
    course_id: string
    title: string
    created_at: string
  }
}

export type MessageRole = 'user' | 'assistant'
export type MessageState = 'answered' | 'refused' | 'failed'

export interface Citation {
  citation_id: string
  claim_no: number
  label: string
  document_id: string
  document_title: string
  version_id: string
  page_no: number
  quote: string
  quote_start: number
  quote_end: number
  source_url: string
}

export interface CitationDetail extends Citation {
  question: string | null
  answer: string
  page_text?: string | null
  page_warning?: string | null
  page_image_url?: string | null
}

export interface QaMessage {
  message_id: string
  session_id: string
  role: MessageRole
  state: MessageState | null
  content: string
  missing_information: string | null
  error_code: string | null
  index_id: string | null
  elapsed_ms: number | null
  created_at: string
  citations: Citation[]
  redacted: boolean
}

export interface QaMessageListResponse {
  items: QaMessage[]
}

export interface AskResponse {
  answer: QaMessage
}

export interface CitationDetailResponse {
  citation: CitationDetail
}

export type FeedbackRating = 'helpful' | 'problem'
export type FeedbackStatus = 'open' | 'processing' | 'resolved'

export type FeedbackReason =
  | 'incorrect_answer'
  | 'missing_evidence'
  | 'citation_unsupported'
  | 'hard_to_understand'
  | 'other'

export interface FeedbackItem {
  feedback_id: string
  message_id: string
  rating: FeedbackRating
  reason_category: string
  comment: string
  status: FeedbackStatus
  handled_note: string | null
  created_at: string | null
  updated_at: string | null
  student: {
    username: string | null
    display_name: string | null
  }
  question: string | null
  answer: string
  citations: Array<{ label: string; page_no: number }>
}

export interface FeedbackListResponse {
  items: FeedbackItem[]
}

export interface AuditItem {
  audit_id: string
  user_id: string | null
  course_id: string | null
  action: string
  object_type: string | null
  object_id: string | null
  request_id: string | null
  detail: Record<string, unknown>
  created_at: string | null
}

export interface AuditListResponse {
  items: AuditItem[]
}

export interface AdminUserListResponse {
  items: User[]
}

export interface AdminUserResponse {
  user: User
}

export interface AdminCourseResponse {
  course: Course
}

export interface RuntimeMeta {
  environment: 'development' | 'test' | 'production' | string
  limits: {
    max_upload_bytes: number
    max_pdf_pages: number
    question_max_chars: number
    final_top_k: number
  }
  embedding: {
    backend: string
    model: string
    revision: string
    dimension: number
  }
  generation: {
    backend: string
    label: string
    external: boolean
  }
  ocr?: {
    backend: string
    enabled: boolean
    note: string
  }
  vector_mode: 'pgvector' | 'array' | string
  request_id: string | null
}

export interface HealthPayload {
  status?: string
}
