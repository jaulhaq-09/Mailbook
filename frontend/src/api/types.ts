export type Bucket = 'urgent' | 'people' | 'documents' | 'updates' | 'noise'
export type RuleType = 'always_urgent' | 'always_mute'

export interface User {
  id: string
  email: string
  name: string
  auth_provider: 'password' | 'google' | 'imap' | 'archive'
  strict_local_privacy: boolean
  digest_hour: number
  created_at?: string
}

export interface AuthResponse {
  user: User
  token: string
  account?: MailAccount
  imported?: number
}

export interface MailAccount {
  id: string
  provider: 'gmail' | 'imap' | 'upload'
  email_address: string
  display_name: string
  sync_status: 'ready' | 'syncing' | 'error'
  sync_error: string | null
  total_estimated: number
  synced_count: number
  auto_sync_enabled: boolean
  last_synced_at: string | null
}

export interface DeadlineItem {
  when: string
  context: string
  source?: string
  due_at?: string
}

export interface EmailAnalysis {
  priority_score: number
  bucket: Bucket
  tldr_bullets: string[]
  deadlines: DeadlineItem[]
  action_required: string
  proof_quote: string
  proof_source: string
  waiting_on_reply: boolean
  suggested_reply: string
  classified_by: 'rules' | 'nlp' | 'gemini'
}

export interface EmailItem {
  id: string
  account_id: string
  account_email?: string
  direction: 'incoming' | 'sent'
  sender_name: string
  sender_email: string
  recipient_email: string
  subject: string
  snippet: string
  body_text: string
  attachment_names: string[]
  attachment_text: string
  unsubscribe_url: string
  trackers_blocked: number
  received_at: string
  is_read: boolean
  is_archived: boolean
  is_starred: boolean
  analysis: EmailAnalysis
}

export interface ActionTask {
  id: string
  email_id: string | null
  title: string
  due_text: string
  proof_quote: string
  proof_source: string
  due_at: string | null
  status: 'pending' | 'done'
  source: 'auto' | 'manual'
  created_at?: string
}

export interface BriefSummary {
  total_active: number
  trackers_blocked_total: number
  waiting_on_count: number
  ai_enabled: boolean
  bucket_counts: Record<Bucket, number>
  must_do: EmailItem[]
  tasks: ActionTask[]
}

export interface NoisySender {
  sender_email: string
  sender_name: string
  count: number
  unread_count: number
  unsubscribe_url: string
  trackers_blocked: number
  latest_subject: string
  sample_subjects: string[]
}

export interface VipRule {
  id: string
  match_pattern: string
  rule_type: RuleType
}

export interface AskResponse {
  answer: string
  citations: { id: string; subject: string; sender: string }[]
  used_ai: boolean
}

export interface HealthStatus {
  status: string
  version: string
  ai_enabled: boolean
  gmail_oauth_configured: boolean
}
