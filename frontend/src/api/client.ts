import type {
  ActionTask,
  AskResponse,
  AuthResponse,
  BriefSummary,
  Bucket,
  EmailItem,
  HealthStatus,
  MailAccount,
  NoisySender,
  RuleType,
  User,
  VipRule,
} from './types'

const BASE = '/api/v1'
const TOKEN_KEY = 'mailbook_auth_token'

export function getAuthToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setAuthToken(token: string | null): void {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers || {})
  const token = getAuthToken()
  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`)
  }

  let res: Response
  try {
    res = await fetch(BASE + path, { ...init, headers })
  } catch {
    throw new ApiError(0, 'Cannot reach backend server. Ensure MailBook backend is running.')
  }

  if (!res.ok) {
    let message = `Request failed (${res.status})`
    try {
      const data = await res.json()
      if (typeof data?.detail === 'string') message = data.detail
    } catch {
      /* ignore json parse failure */
    }
    throw new ApiError(res.status, message)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

const json = (body: unknown, method = 'POST'): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export const api = {
  health: () => request<HealthStatus>('/health'),

  // Account Registration / Login & 1-Step Email Auth
  register: (payload: { name: string; email: string; password: string }) =>
    request<AuthResponse>('/auth/register', json(payload)),
  login: (payload: { email: string; password: string }) =>
    request<AuthResponse>('/auth/login', json(payload)),
  emailLogin: (payload: {
    email_address: string
    password: string
    imap_host?: string
    imap_port?: number
  }) => request<AuthResponse>('/auth/email-login', json(payload)),

  archiveLogin: (file: File, email_address = '') => {
    const form = new FormData()
    form.append('file', file, file.name)
    if (email_address) form.append('email_address', email_address)
    return request<AuthResponse>('/auth/archive-login', { method: 'POST', body: form })
  },

  gmailLoginUrl: () => request<{ url: string }>('/accounts/gmail/login-url'),
  oauthExchange: (code: string) => request<AuthResponse>('/auth/oauth-exchange', json({ code })),

  getMe: () => request<{ user: User }>('/auth/me'),
  updateProfile: (patch: { name?: string; strict_local_privacy?: boolean; digest_hour?: number }) =>
    request<{ user: User }>('/auth/profile', json(patch, 'PATCH')),
  logout: () => request<{ ok: boolean }>('/auth/logout', { method: 'POST' }),
  wipeAccountData: () => request<{ ok: boolean }>('/auth/me', { method: 'DELETE' }),

  // Accounts & Ingestion
  listAccounts: () => request<MailAccount[]>('/accounts'),
  connectImap: (payload: {
    email_address: string
    password: string
    imap_host?: string
    imap_port: number
  }) => request<{ account: MailAccount }>('/accounts/imap', json(payload)),
  gmailAuthUrl: () => request<{ url: string }>('/accounts/gmail/auth-url'),
  syncAccount: (accountId: string) =>
    request<{ ok: boolean; added: number }>(`/accounts/${accountId}/sync`, { method: 'POST' }),
  deleteAccount: (accountId: string) => request<{ ok: boolean }>(`/accounts/${accountId}`, { method: 'DELETE' }),
  uploadArchive: (file: File) => {
    const form = new FormData()
    form.append('file', file, file.name)
    return request<{ account: MailAccount; imported: number }>('/accounts/upload', { method: 'POST', body: form })
  },

  // Brief, Emails, Waiting-On & Cleaner
  getBrief: (account_id?: string) => {
    const suffix = account_id ? `?account_id=${encodeURIComponent(account_id)}` : ''
    return request<BriefSummary>(`/brief${suffix}`)
  },
  listEmails: (params?: { bucket?: Bucket | 'all'; q?: string; unread_only?: boolean; account_id?: string }) => {
    const qs = new URLSearchParams()
    if (params?.bucket && params.bucket !== 'all') qs.set('bucket', params.bucket)
    if (params?.q) qs.set('q', params.q)
    if (params?.unread_only) qs.set('unread_only', 'true')
    if (params?.account_id) qs.set('account_id', params.account_id)
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return request<EmailItem[]>(`/emails${suffix}`)
  },
  listWaitingOn: () => request<EmailItem[]>('/waiting-on'),
  listNoisySenders: () => request<NoisySender[]>('/cleaner/senders'),
  archiveSender: (sender_email: string) =>
    request<{ archived: number; batch_id: string }>('/cleaner/sender-archive', json({ sender_email })),
  undoArchive: (batch_id: string) =>
    request<{ restored: number }>('/cleaner/undo-archive', json({ batch_id })),

  patchEmail: (
    id: string,
    patch: { is_read?: boolean; is_archived?: boolean; is_starred?: boolean; bucket?: Bucket; waiting_on_reply?: boolean }
  ) => request<EmailItem>(`/emails/${id}`, json(patch, 'PATCH')),
  bulkArchive: (bucket: Bucket, older_than_days = 0) =>
    request<{ archived: number; batch_id: string }>('/emails/bulk-archive', json({ bucket, older_than_days })),
  draftReply: (id: string, tone: 'formal' | 'friendly' | 'brief' | 'decline' | 'followup', extra_instructions = '') =>
    request<{ draft: string }>(`/emails/${id}/draft-reply`, json({ tone, extra_instructions })),
  sendReply: (id: string, body: string) =>
    request<{ ok: boolean; mode: string }>(`/emails/${id}/send-reply`, json({ body })),

  // Tasks & Rules & Ask
  listTasks: () => request<ActionTask[]>('/tasks'),
  createTask: (title: string, due_text: string, email_id?: string) =>
    request<ActionTask>('/tasks', json({ title, due_text, email_id })),
  patchTask: (id: string, status: 'pending' | 'done') =>
    request<ActionTask>(`/tasks/${id}`, json({ status }, 'PATCH')),
  deleteTask: (id: string) => request<{ ok: boolean }>(`/tasks/${id}`, { method: 'DELETE' }),

  listRules: () => request<VipRule[]>('/rules'),
  addRule: (match_pattern: string, rule_type: RuleType) =>
    request<VipRule>('/rules', json({ match_pattern, rule_type })),
  deleteRule: (id: string) => request<{ ok: boolean }>(`/rules/${id}`, { method: 'DELETE' }),

  askInbox: (question: string) => request<AskResponse>('/ask', json({ question })),
  reanalyze: () => request<{ updated: number }>('/reanalyze', { method: 'POST' }),

  downloadBriefPdf: async () => {
    const token = getAuthToken()
    const res = await fetch(`${BASE}/digest/pdf`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
    if (!res.ok) throw new ApiError(res.status, 'Could not generate PDF brief.')
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'MailBook-Action-Brief.pdf'
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  },
}
