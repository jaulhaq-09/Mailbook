import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { api, ApiError, setAuthToken } from '../api/client'
import { CountdownBadge } from '../components/CountdownBadge'
import type {
  ActionTask,
  AskResponse,
  BriefSummary,
  Bucket,
  EmailItem,
  MailAccount,
  NoisySender,
  RuleType,
  User,
  VipRule,
} from '../api/types'

export type NavView = 'overview' | 'inbox' | 'tasks' | 'cleaner' | 'ask' | 'settings'

const BUCKETS: { id: Bucket | 'all'; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'urgent', label: 'Important' },
  { id: 'people', label: 'People' },
  { id: 'documents', label: 'Files & Bills' },
  { id: 'updates', label: 'Updates' },
  { id: 'noise', label: 'Promotions' },
]

const AVATAR_TONES = ['#6366f1', '#ec4899', '#0ea5e9', '#10b981', '#f59e0b', '#8b5cf6', '#f43f5e']

function avatarColor(seed: string): string {
  let hash = 0
  for (let i = 0; i < seed.length; i++) hash = seed.charCodeAt(i) + ((hash << 5) - hash)
  return AVATAR_TONES[Math.abs(hash) % AVATAR_TONES.length]
}

function initials(name: string, email: string): string {
  const clean = (name || email || '?').trim()
  const parts = clean.split(/[\s.@]+/).filter(Boolean)
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase()
  return clean.slice(0, 2).toUpperCase()
}

function formatFriendlyDate(iso: string | null): string {
  if (!iso) return ''
  const dt = new Date(iso)
  const diffMin = Math.round((Date.now() - dt.getTime()) / 60000)
  if (diffMin < 1) return 'Just now'
  if (diffMin < 60) return `${diffMin}m ago`
  const diffHr = Math.round(diffMin / 60)
  if (diffHr < 24) return `${diffHr}h ago`
  return dt.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

function greetingPhrase(): string {
  const hr = new Date().getHours()
  if (hr < 12) return 'Good morning'
  if (hr < 17) return 'Good afternoon'
  return 'Good evening'
}

function cleanDisplayText(raw: string): string {
  if (!raw) return ''
  return raw
    .replace(/\*([^\n*]{1,90})\*/g, '$1')
    .replace(/<(https?:\/\/[^>]+)>/g, (_, url: string) =>
      url.length > 75 ? `${url.slice(0, 52)}...` : url
    )
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}

const ASK_SUGGESTIONS: { title: string; subtitle: string; prompt: string }[] = [
  {
    title: 'Upcoming deadlines & exams',
    subtitle: 'Find due dates across emails and PDFs',
    prompt: 'What exams, assignments, or deadlines are coming up?',
  },
  {
    title: 'Emails with PDF attachments',
    subtitle: 'Summarize documents, receipts, or circulars',
    prompt: 'Summarize emails with PDF attachments or bills',
  },
  {
    title: 'Important unread messages',
    subtitle: 'Highlight unread urgent notifications',
    prompt: 'What are the most important unread emails I need to act on?',
  },
  {
    title: 'Replies I am waiting on',
    subtitle: 'Check sent threads with open questions',
    prompt: 'Which sent emails are still waiting on a reply?',
  },
]

interface Props {
  user: User
  nav: NavView
  setNav: (v: NavView) => void
  globalSearch: string
  onWipeAccount: () => void
}

export function Workspace({ user, nav, setNav, globalSearch, onWipeAccount }: Props) {
  const [bucket, setBucket] = useState<Bucket | 'all'>('all')
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [taskTab, setTaskTab] = useState<'todo' | 'waiting'>('todo')

  const [brief, setBrief] = useState<BriefSummary | null>(null)
  const [emails, setEmails] = useState<EmailItem[]>([])
  const [waitingList, setWaitingList] = useState<EmailItem[]>([])
  const [noisySenders, setNoisySenders] = useState<NoisySender[]>([])
  const [selected, setSelected] = useState<EmailItem | null>(null)
  const [accounts, setAccounts] = useState<MailAccount[]>([])
  const [tasks, setTasks] = useState<ActionTask[]>([])
  const [rules, setRules] = useState<VipRule[]>([])

  const [busy, setBusy] = useState(false)
  const [banner, setBanner] = useState<string | null>(null)
  const [undoBatchId, setUndoBatchId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const [imapPassShow, setImapPassShow] = useState(false)
  const [showOnboardServer, setShowOnboardServer] = useState(false)
  const [connectModalOpen, setConnectModalOpen] = useState(false)
  const [connectTab, setConnectTab] = useState<'gmail' | 'imap' | 'archive'>('gmail')
  const [showGmailHelp, setShowGmailHelp] = useState(false)
  const [activeAccountId, setActiveAccountId] = useState<string>('all')
  const [pendingConfirm, setPendingConfirm] = useState<
    { kind: 'account'; accountId: string; emailAddress: string } | { kind: 'wipe' } | null
  >(null)
  const autoPromptedRef = useRef(false)

  const [replyText, setReplyText] = useState('')
  const [replyTone, setReplyTone] = useState<'formal' | 'friendly' | 'brief' | 'decline' | 'followup'>('formal')
  const [replyBusy, setReplyBusy] = useState(false)
  const [replyOpen, setReplyOpen] = useState(false)
  const [showCompletedTasks, setShowCompletedTasks] = useState(false)

  const [question, setQuestion] = useState('')
  const [askAnswer, setAskAnswer] = useState<AskResponse | null>(null)
  const [askBusy, setAskBusy] = useState(false)

  const [newTaskTitle, setNewTaskTitle] = useState('')
  const [newTaskDue, setNewTaskDue] = useState('')

  const [imapEmail, setImapEmail] = useState('')
  const [imapPass, setImapPass] = useState('')
  const [imapHost, setImapHost] = useState('')
  const [imapPort, setImapPort] = useState(993)

  const [rulePattern, setRulePattern] = useState('')
  const [ruleType, setRuleType] = useState<RuleType>('always_urgent')

  const refreshAll = useCallback(async () => {
    try {
      const selectedAcc = activeAccountId === 'all' ? undefined : activeAccountId
      const [b, accs, ts, rs, list, wait, senders] = await Promise.all([
        api.getBrief(selectedAcc),
        api.listAccounts(),
        api.listTasks(),
        api.listRules(),
        api.listEmails({ bucket, q: globalSearch, unread_only: unreadOnly, account_id: selectedAcc }),
        api.listWaitingOn(),
        api.listNoisySenders(),
      ])
      setBrief(b)
      setAccounts(accs)
      if (activeAccountId !== 'all' && !accs.some((a) => a.id === activeAccountId)) {
        setActiveAccountId('all')
      }
      if (accs.length === 0 && !autoPromptedRef.current) {
        autoPromptedRef.current = true
        setConnectModalOpen(true)
      }
      setTasks(ts)
      setRules(rs)
      setEmails(list)
      setWaitingList(wait)
      setNoisySenders(senders)
      setSelected((prev) => (prev ? list.find((item) => item.id === prev.id) ?? list[0] ?? null : list[0] ?? null))
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthToken(null)
        window.location.reload()
        return
      }
      setError(err instanceof Error ? err.message : 'Failed to load workspace')
    }
  }, [bucket, globalSearch, unreadOnly, activeAccountId])

  useEffect(() => {
    void refreshAll()
  }, [refreshAll, user.strict_local_privacy])

  const anySyncing = accounts.some((a) => a.sync_status === 'syncing')
  useEffect(() => {
    const interval = window.setInterval(() => {
      void refreshAll()
    }, anySyncing ? 4500 : 120000)
    return () => window.clearInterval(interval)
  }, [anySyncing, refreshAll])

  useEffect(() => {
    if (selected) {
      setReplyText(selected.analysis.suggested_reply || '')
      setReplyOpen(false)
    }
  }, [selected?.id])

  const handleSyncNow = async () => {
    if (accounts.length === 0) return
    setBusy(true)
    setError(null)
    try {
      let totalAdded = 0
      for (const acc of accounts) {
        if (acc.provider !== 'upload') {
          const r = await api.syncAccount(acc.id)
          totalAdded += r.added
        }
      }
      setBanner(totalAdded > 0 ? `Synced ${totalAdded} new emails.` : 'Your inbox is up to date.')
      await refreshAll()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sync failed')
    } finally {
      setBusy(false)
    }
  }

  const handleUploadArchive = async (file: File) => {
    setBusy(true)
    setError(null)
    try {
      const res = await api.uploadArchive(file)
      setBanner(`Imported ${res.imported} emails from ${file.name}.`)
      setConnectModalOpen(false)
      await refreshAll()
      setNav('inbox')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed')
    } finally {
      setBusy(false)
    }
  }

  const handleConnectImap = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await api.connectImap({
        email_address: imapEmail,
        password: imapPass,
        imap_host: imapHost.trim() || undefined,
        imap_port: Number(imapPort),
      })
      setBanner(`Connected ${imapEmail}! Syncing your inbox now...`)
      setImapEmail('')
      setImapPass('')
      setImapHost('')
      setConnectModalOpen(false)
      await refreshAll()
      setNav('overview')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'IMAP connection failed')
    } finally {
      setBusy(false)
    }
  }

  const handleBulkArchiveNoise = async () => {
    setBusy(true)
    try {
      const res = await api.bulkArchive('noise')
      setUndoBatchId(res.batch_id || null)
      setBanner(`Cleaned up ${res.archived} promotional emails.`)
      await refreshAll()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Clean up failed')
    } finally {
      setBusy(false)
    }
  }

  const handleArchiveSender = async (senderEmail: string) => {
    setBusy(true)
    try {
      const res = await api.archiveSender(senderEmail)
      setUndoBatchId(res.batch_id || null)
      setBanner(`Archived ${res.archived} emails from ${senderEmail}.`)
      await refreshAll()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to archive sender')
    } finally {
      setBusy(false)
    }
  }

  const handleUndoArchive = async () => {
    if (!undoBatchId) return
    setBusy(true)
    try {
      const res = await api.undoArchive(undoBatchId)
      setUndoBatchId(null)
      setBanner(`Restored ${res.restored} emails back to your inbox.`)
      await refreshAll()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Undo failed')
    } finally {
      setBusy(false)
    }
  }

  const handleGenerateDraft = async (toneOverride?: typeof replyTone) => {
    if (!selected) return
    setReplyBusy(true)
    try {
      const res = await api.draftReply(selected.id, toneOverride || replyTone)
      setReplyText(res.draft)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not draft reply')
    } finally {
      setReplyBusy(false)
    }
  }

  const handleSendReply = async () => {
    if (!selected || !replyText.trim()) return
    setReplyBusy(true)
    try {
      const res = await api.sendReply(selected.id, replyText)
      setBanner(res.mode === 'archive_recorded' ? 'Reply saved locally.' : 'Reply sent!')
      await refreshAll()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send reply')
    } finally {
      setReplyBusy(false)
    }
  }

  const runAskQuery = async (qText: string) => {
    const trimmed = qText.trim()
    if (!trimmed) return
    setQuestion(trimmed)
    setAskBusy(true)
    try {
      const res = await api.askInbox(trimmed)
      setAskAnswer(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Search failed')
    } finally {
      setAskBusy(false)
    }
  }

  const handleAsk = async (e: FormEvent) => {
    e.preventDefault()
    await runAskQuery(question)
  }

  const openEmail = (item: EmailItem) => {
    setBucket('all')
    setSelected(item)
    setNav('inbox')
  }

  const openEmailById = async (emailId: string) => {
    const found = emails.find((e) => e.id === emailId)
    if (found) {
      openEmail(found)
      return
    }
    setBucket('all')
    const allList = await api.listEmails({ bucket: 'all' })
    const match = allList.find((e) => e.id === emailId)
    if (match) {
      setEmails(allList)
      setSelected(match)
    }
    setNav('inbox')
  }

  const requestRemoveAccount = (accountId: string, emailAddress: string) => {
    setPendingConfirm({ kind: 'account', accountId, emailAddress })
  }

  const executeConfirmedAction = async () => {
    if (!pendingConfirm) return
    if (pendingConfirm.kind === 'wipe') {
      setPendingConfirm(null)
      onWipeAccount()
      return
    }
    const { accountId, emailAddress } = pendingConfirm
    setBusy(true)
    setError(null)
    try {
      await api.deleteAccount(accountId)
      if (activeAccountId === accountId) setActiveAccountId('all')
      setPendingConfirm(null)
      setBanner(`Removed ${emailAddress}.`)
      await refreshAll()
    } catch (err) {
      setPendingConfirm(null)
      setError(err instanceof Error ? err.message : 'Could not remove inbox')
    } finally {
      setBusy(false)
    }
  }

  const counts = brief?.bucket_counts || { urgent: 0, people: 0, documents: 0, updates: 0, noise: 0 }
  const totalSynced = accounts.reduce((acc, a) => acc + (a.synced_count || 0), 0)
  const totalEst = accounts.reduce((acc, a) => acc + (a.total_estimated || 0), 0)
  const firstName = (user.name || user.email.split('@')[0]).split(' ')[0]
  const gmailCodeLen = imapPass.replace(/\s+/g, '').length
  const pendingTasks = tasks.filter((t) => t.status === 'pending')
  const nowMs = Date.now()
  const activeUpcomingTasks = pendingTasks.filter((t) => !t.due_at || new Date(t.due_at).getTime() >= nowMs)
  const overdueTasks = pendingTasks.filter((t) => t.due_at && new Date(t.due_at).getTime() < nowMs)
  const completedTasks = tasks.filter((t) => t.status === 'done')
  const overviewTodoList = [...activeUpcomingTasks, ...overdueTasks].slice(0, 5)

  const breakdown = useMemo(() => {
    const total = Math.max(1, brief?.total_active || 1)
    return [
      { key: 'urgent', label: 'Important', count: counts.urgent, pct: (counts.urgent / total) * 100, color: '#f43f5e' },
      { key: 'people', label: 'People', count: counts.people, pct: (counts.people / total) * 100, color: '#6366f1' },
      { key: 'documents', label: 'Files & Bills', count: counts.documents, pct: (counts.documents / total) * 100, color: '#8b5cf6' },
      { key: 'updates', label: 'Updates', count: counts.updates, pct: (counts.updates / total) * 100, color: '#0ea5e9' },
      { key: 'noise', label: 'Promotions', count: counts.noise, pct: (counts.noise / total) * 100, color: '#10b981' },
    ]
  }, [brief?.total_active, counts])

  return (
    <div className="ws-shell">
      <aside className="ws-sidebar">
        <div className="ws-nav">
          <button type="button" className={nav === 'overview' ? 'on' : ''} onClick={() => setNav('overview')}>
            <span className="nav-label">
              <span className="nav-ico indigo">
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2">
                  <rect x="3" y="3" width="7" height="9" rx="1.5" />
                  <rect x="14" y="3" width="7" height="5" rx="1.5" />
                  <rect x="14" y="12" width="7" height="9" rx="1.5" />
                  <rect x="3" y="16" width="7" height="5" rx="1.5" />
                </svg>
              </span>
              Overview
            </span>
          </button>

          <button
            type="button"
            className={nav === 'inbox' ? 'on' : ''}
            onClick={() => {
              setBucket('all')
              setNav('inbox')
            }}
          >
            <span className="nav-label">
              <span className="nav-ico sky">
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2">
                  <rect x="3" y="5" width="18" height="14" rx="2" />
                  <path d="m3 7 9 6 9-6" />
                </svg>
              </span>
              Inbox
            </span>
            <em className="badge">{brief?.total_active ?? 0}</em>
          </button>

          <button type="button" className={nav === 'tasks' ? 'on' : ''} onClick={() => setNav('tasks')}>
            <span className="nav-label">
              <span className="nav-ico amber">
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="M9 11l3 3L22 4" />
                  <path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11" />
                </svg>
              </span>
              Tasks
            </span>
            {pendingTasks.length > 0 && <em className="badge amber">{pendingTasks.length}</em>}
          </button>

          <button type="button" className={nav === 'cleaner' ? 'on' : ''} onClick={() => setNav('cleaner')}>
            <span className="nav-label">
              <span className="nav-ico emerald">
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2">
                  <path d="m12 3 1.8 4.2L18 9l-4.2 1.8L12 15l-1.8-4.2L6 9l4.2-1.8L12 3z" />
                  <path d="M5 19l1-2 2-1-2-1-1-2-1 2-2 1 2 1 1 2z" />
                </svg>
              </span>
              Clean Up
            </span>
            {counts.noise > 0 && <em className="badge emerald">{counts.noise}</em>}
          </button>

          <button type="button" className={nav === 'ask' ? 'on' : ''} onClick={() => setNav('ask')}>
            <span className="nav-label">
              <span className="nav-ico violet">
                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2">
                  <circle cx="11" cy="11" r="7" />
                  <path d="m20 20-3.5-3.5" />
                </svg>
              </span>
              Ask AI
            </span>
          </button>
        </div>

        <div className="nav-sep" />

        <div className="side-mailboxes">
          <div className="side-mb-head">
            <span>TRACKED INBOXES</span>
            <button
              type="button"
              className="link-btn"
              onClick={() => {
                setError(null)
                setConnectTab('gmail')
                setConnectModalOpen(true)
              }}
            >
              + Add
            </button>
          </div>
          {accounts.length > 1 && (
            <button
              type="button"
              className={`side-mb-btn ${activeAccountId === 'all' ? 'on' : ''}`}
              onClick={() => setActiveAccountId('all')}
            >
              <span>All Inboxes ({accounts.length})</span>
              <em>{totalSynced}</em>
            </button>
          )}
          {accounts.map((a) => (
            <div key={a.id} className={`side-mb-row ${activeAccountId === a.id ? 'on' : ''}`}>
              <button
                type="button"
                className="side-mb-main"
                onClick={() => setActiveAccountId((prev) => (prev === a.id && accounts.length > 1 ? 'all' : a.id))}
                title={a.email_address}
              >
                <span className="side-mb-addr">
                  <i className={`dot ${a.sync_status === 'syncing' ? 'pulse' : 'live'}`} />
                  {a.email_address}
                </span>
                <em>{a.synced_count}</em>
              </button>
              <button
                type="button"
                className="side-mb-del"
                title={`Remove ${a.email_address}`}
                onClick={() => requestRemoveAccount(a.id, a.email_address)}
              >
                &times;
              </button>
            </div>
          ))}
        </div>

        <div className="ws-side-footer">
          <div className="sync-card">
            <div className="sync-top">
              <span className={`dot ${anySyncing ? 'pulse' : 'live'}`} />
              <span>{anySyncing ? 'Syncing...' : 'Live Sync'}</span>
              <button
                type="button"
                className="sync-refresh-btn"
                onClick={handleSyncNow}
                disabled={busy || accounts.length === 0}
                title="Refresh inbox"
              >
                ↻
              </button>
            </div>
            <div className="sync-count">
              {totalSynced.toLocaleString()} emails
              {totalEst > totalSynced ? ` of ~${totalEst.toLocaleString()}` : ''}
            </div>
            {anySyncing && totalEst > 0 && (
              <div className="progress-track">
                <div
                  className="progress-fill"
                  style={{ width: `${Math.min(100, Math.round((totalSynced / totalEst) * 100))}%` }}
                />
              </div>
            )}
          </div>
        </div>
      </aside>

      <main className="ws-main">
        {banner && (
          <div className="toast success">
            <div className="toast-left">
              <span>{banner}</span>
              {undoBatchId && (
                <button type="button" className="undo-btn" onClick={handleUndoArchive} disabled={busy}>
                  Undo
                </button>
              )}
            </div>
            <button
              type="button"
              onClick={() => {
                setBanner(null)
                setUndoBatchId(null)
              }}
            >
              &times;
            </button>
          </div>
        )}
        {error && (
          <div className="toast error">
            <span>{error}</span>
            <button type="button" onClick={() => setError(null)}>&times;</button>
          </div>
        )}

        {nav === 'overview' && (
          <div className="panel-scroll view-enter">
            <div className="hero-banner">
              <div>
                <h1>
                  {greetingPhrase()}, {firstName}
                </h1>
                <p>
                  {accounts.length === 0
                    ? 'Connect your Gmail, Outlook, or work email to start sorting messages and deadlines automatically.'
                    : brief && brief.total_active > 0
                      ? `We sorted ${brief.total_active} emails and blocked ${brief.trackers_blocked_total} hidden trackers for you.`
                      : 'Your inbox is sparkling clean.'}
                </p>
              </div>
              {accounts.length === 0 ? (
                <button
                  type="button"
                  className="btn gradient-btn"
                  onClick={() => {
                    setError(null)
                    setConnectModalOpen(true)
                  }}
                >
                  + Connect Email
                </button>
              ) : (
                counts.noise > 0 && (
                  <button type="button" className="btn gradient-btn" onClick={handleBulkArchiveNoise} disabled={busy}>
                    Clean {counts.noise} Promotions
                  </button>
                )
              )}
            </div>

            <div className="kpi-grid">
              <div
                className="kpi-card rose"
                onClick={() => {
                  setBucket('urgent')
                  setNav('inbox')
                }}
              >
                <div className="kpi-icon rose">!</div>
                <div>
                  <strong>{counts.urgent}</strong>
                  <span>Important</span>
                </div>
              </div>
              <div
                className="kpi-card indigo"
                onClick={() => {
                  setBucket('people')
                  setNav('inbox')
                }}
              >
                <div className="kpi-icon indigo">@</div>
                <div>
                  <strong>{counts.people}</strong>
                  <span>People</span>
                </div>
              </div>
              <div className="kpi-card amber" onClick={() => setNav('tasks')}>
                <div className="kpi-icon amber">✓</div>
                <div>
                  <strong>{pendingTasks.length}</strong>
                  <span>To-Do Items</span>
                </div>
              </div>
              <div className="kpi-card emerald" onClick={() => setNav('cleaner')}>
                <div className="kpi-icon emerald">🛡</div>
                <div>
                  <strong>{brief?.trackers_blocked_total ?? 0}</strong>
                  <span>Trackers Blocked</span>
                </div>
              </div>
            </div>

            <div className="health-strip-card">
              <div className="health-head">
                <strong>Inbox Mix</strong>
                <span>Click any segment to filter</span>
              </div>
              <div className="health-bar">
                {breakdown.map(
                  (seg) =>
                    seg.count > 0 && (
                      <div
                        key={seg.key}
                        className="health-seg"
                        style={{ width: `${Math.max(4, seg.pct)}%`, background: seg.color }}
                        title={`${seg.label}: ${seg.count}`}
                        onClick={() => {
                          setBucket(seg.key as Bucket)
                          setNav('inbox')
                        }}
                      />
                    )
                )}
              </div>
              <div className="health-legend">
                {breakdown.map((seg) => (
                  <button
                    key={seg.key}
                    type="button"
                    className="legend-chip"
                    onClick={() => {
                      setBucket(seg.key as Bucket)
                      setNav('inbox')
                    }}
                  >
                    <i style={{ background: seg.color }} />
                    {seg.label} <b>{seg.count}</b>
                  </button>
                ))}
              </div>
            </div>

            <div className="overview-cols">
              <section>
                <div className="sec-head">
                  <h2>Needs Your Attention</h2>
                  <button
                    type="button"
                    className="link-btn"
                    onClick={() => {
                      setBucket('urgent')
                      setNav('inbox')
                    }}
                  >
                    See all {counts.urgent > 0 ? `(${counts.urgent})` : ''} &rarr;
                  </button>
                </div>
                <div className="card-stack">
                  {brief?.must_do.length === 0 ? (
                    <div className="empty-card">All caught up! No urgent emails right now.</div>
                  ) : (
                    brief?.must_do.slice(0, 4).map((item) => (
                      <article key={item.id} className="mail-card" onClick={() => openEmail(item)}>
                        <div className="mail-card-row">
                          <span
                            className="sender-avatar"
                            style={{ background: avatarColor(item.sender_email) }}
                          >
                            {initials(item.sender_name, item.sender_email)}
                          </span>
                          <div className="mail-card-head">
                            <div className="mail-card-meta">
                              <strong>{item.sender_name || item.sender_email}</strong>
                              <span className="dot-sep">&bull;</span>
                              <span>{formatFriendlyDate(item.received_at)}</span>
                            </div>
                            <h3>{item.subject}</h3>
                          </div>
                          {item.analysis.deadlines[0] && (
                            <CountdownBadge
                              dueAt={item.analysis.deadlines[0].due_at}
                              fallbackText={item.analysis.deadlines[0].when}
                            />
                          )}
                        </div>
                        <p className="card-summary">{cleanDisplayText(item.analysis.tldr_bullets[0] || item.snippet)}</p>
                        <div className="card-foot">
                          {item.analysis.proof_quote && (
                            <span className="quote-tag">
                              &ldquo;{cleanDisplayText(item.analysis.proof_quote).slice(0, 88)}
                              {item.analysis.proof_quote.length > 88 ? '...' : ''}&rdquo;
                            </span>
                          )}
                          {item.attachment_names.length > 0 && (
                            <span className="chip violet">📎 {item.attachment_names[0]}</span>
                          )}
                          {accounts.length > 1 && item.account_email && (
                            <span className="chip acc-source-chip">{item.account_email}</span>
                          )}
                        </div>
                      </article>
                    ))
                  )}
                </div>
              </section>

              <section>
                <div className="sec-head">
                  <h2>Quick To-Do</h2>
                  <button type="button" className="link-btn" onClick={() => setNav('tasks')}>
                    Manage ({pendingTasks.length})
                  </button>
                </div>
                <div className="todo-card">
                  {overviewTodoList.length === 0 ? (
                    <div className="empty-card">No pending deadlines!</div>
                  ) : (
                    overviewTodoList.map((t) => (
                      <label key={t.id} className="todo-row">
                        <input
                          type="checkbox"
                          checked={false}
                          onChange={() => void api.patchTask(t.id, 'done').then(refreshAll)}
                        />
                        <div className="todo-text">
                          <span>{t.title}</span>
                          {(t.due_at || t.due_text) && (
                            <CountdownBadge dueAt={t.due_at} fallbackText={t.due_text} />
                          )}
                        </div>
                      </label>
                    ))
                  )}
                </div>
              </section>
            </div>
          </div>
        )}

        {nav === 'inbox' && (
          <div className="inbox-split view-enter">
            <div className="inbox-list-col">
              <div className="inbox-controls">
                <div className="inbox-controls-meta">
                  <span>{emails.length} messages</span>
                  <label className="unread-toggle">
                    <input type="checkbox" checked={unreadOnly} onChange={(e) => setUnreadOnly(e.target.checked)} />
                    Unread only
                  </label>
                </div>
                <div className="bucket-strip">
                  {BUCKETS.map((b) => (
                    <button
                      key={b.id}
                      type="button"
                      className={bucket === b.id ? 'on' : ''}
                      onClick={() => setBucket(b.id)}
                    >
                      {b.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="email-scroll">
                {emails.length === 0 ? (
                  <div className="empty-card">No emails here.</div>
                ) : (
                  emails.map((e) => (
                    <div
                      key={e.id}
                      className={`email-row ${selected?.id === e.id ? 'active' : ''} ${e.is_read ? '' : 'unread'}`}
                      onClick={() => setSelected(e)}
                    >
                      <span className="sender-avatar sm" style={{ background: avatarColor(e.sender_email) }}>
                        {initials(e.sender_name, e.sender_email)}
                      </span>
                      <div className="row-content">
                        <div className="row-top">
                          <span className="row-sender">{e.sender_name || e.sender_email}</span>
                          <span className="row-date">{formatFriendlyDate(e.received_at)}</span>
                        </div>
                        <div className="row-subj">{e.subject}</div>
                        <div className="row-snip">{e.analysis.tldr_bullets[0] || e.snippet}</div>
                        {(e.analysis.deadlines[0] || e.attachment_names.length > 0 || (accounts.length > 1 && e.account_email)) && (
                          <div className="row-tags">
                            {e.analysis.deadlines[0] && (
                              <CountdownBadge
                                dueAt={e.analysis.deadlines[0].due_at}
                                fallbackText={e.analysis.deadlines[0].when}
                              />
                            )}
                            {e.attachment_names.length > 0 && <span className="chip violet">PDF</span>}
                            {accounts.length > 1 && e.account_email && (
                              <span className="chip acc-source-chip">{e.account_email}</span>
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>

            <div className="inbox-detail-col">
              {selected ? (
                <div className="detail-scroll">
                  <div className="detail-head">
                    <div className="detail-badges">
                      <span className={`chip ${selected.analysis.bucket}`}>{selected.analysis.bucket}</span>
                      {selected.analysis.deadlines[0] && (
                        <CountdownBadge
                          dueAt={selected.analysis.deadlines[0].due_at}
                          fallbackText={selected.analysis.deadlines[0].when}
                        />
                      )}
                      {selected.trackers_blocked > 0 && (
                        <span className="chip emerald">🛡 {selected.trackers_blocked} trackers blocked</span>
                      )}
                      {accounts.length > 1 && selected.account_email && (
                        <span className="chip acc-source-chip">{selected.account_email}</span>
                      )}
                    </div>
                    <div className="detail-actions">
                      <button
                        type="button"
                        className="btn primary"
                        onClick={() => setReplyOpen((o) => !o)}
                      >
                        {replyOpen ? 'Hide Reply' : 'Quick Reply'}
                      </button>
                      <button
                        type="button"
                        className="btn soft-btn"
                        onClick={async () => {
                          await api.createTask(
                            selected.subject,
                            selected.analysis.deadlines[0]?.when || '',
                            selected.id
                          )
                          setBanner('Added to To-Do list.')
                          await refreshAll()
                        }}
                      >
                        + Add Task
                      </button>
                      {selected.unsubscribe_url?.startsWith('http') && (
                        <a href={selected.unsubscribe_url} target="_blank" rel="noreferrer" className="btn ghost">
                          Unsubscribe
                        </a>
                      )}
                      <button
                        type="button"
                        className="btn ghost"
                        onClick={() => void api.patchEmail(selected.id, { is_read: !selected.is_read }).then(refreshAll)}
                      >
                        {selected.is_read ? 'Mark Unread' : 'Mark Read'}
                      </button>
                      <button
                        type="button"
                        className="btn ghost"
                        onClick={() => void api.patchEmail(selected.id, { is_archived: true }).then(refreshAll)}
                      >
                        Archive
                      </button>
                    </div>
                  </div>

                  <h2>{selected.subject}</h2>
                  <div className="detail-sender-row">
                    <span className="sender-avatar" style={{ background: avatarColor(selected.sender_email) }}>
                      {initials(selected.sender_name, selected.sender_email)}
                    </span>
                    <div>
                      <strong>{selected.sender_name || selected.sender_email}</strong>
                      <div className="muted" style={{ fontSize: '0.82rem' }}>
                        {selected.sender_email} &bull; {new Date(selected.received_at).toLocaleString()}
                      </div>
                    </div>
                  </div>

                  {replyOpen && (
                    <div className="reply-box">
                      <div className="reply-head">
                        <h4>Reply to {selected.sender_name || selected.sender_email}</h4>
                        <div className="tone-row">
                          <select value={replyTone} onChange={(e) => setReplyTone(e.target.value as typeof replyTone)}>
                            <option value="formal">Formal</option>
                            <option value="friendly">Friendly</option>
                            <option value="brief">Quick</option>
                            <option value="decline">Decline</option>
                            <option value="followup">Follow-Up</option>
                          </select>
                          <button type="button" className="btn soft-btn" onClick={() => void handleGenerateDraft()} disabled={replyBusy}>
                            {replyBusy ? 'Drafting...' : 'Smart Draft'}
                          </button>
                        </div>
                      </div>
                      <textarea
                        rows={4}
                        placeholder="Write a reply or click Smart Draft..."
                        value={replyText}
                        onChange={(e) => setReplyText(e.target.value)}
                      />
                      <div className="reply-foot">
                        <button
                          type="button"
                          className="btn primary"
                          onClick={handleSendReply}
                          disabled={replyBusy || !replyText.trim()}
                        >
                          Send Reply
                        </button>
                      </div>
                    </div>
                  )}

                  <div className="tldr-box">
                    <h4>Key Takeaways</h4>
                    <ul>
                      {selected.analysis.tldr_bullets.map((b, i) => (
                        <li key={i}>{cleanDisplayText(b)}</li>
                      ))}
                    </ul>
                    {selected.analysis.proof_quote && (
                      <div className="proof-strip">
                        <strong>{selected.analysis.proof_source || 'Source'}:</strong> &ldquo;
                        {cleanDisplayText(selected.analysis.proof_quote)}&rdquo;
                      </div>
                    )}
                  </div>

                  {selected.attachment_text && (
                    <div className="att-box">
                      <h4>Attachment Text ({selected.attachment_names.join(', ')})</h4>
                      <pre>{cleanDisplayText(selected.attachment_text)}</pre>
                    </div>
                  )}

                  <div className="body-box">
                    <pre>{cleanDisplayText(selected.body_text || selected.snippet)}</pre>
                  </div>
                </div>
              ) : (
                <div className="empty-card">Select an email to read its summary and details.</div>
              )}
            </div>
          </div>
        )}

        {nav === 'tasks' && (
          <div className="panel-scroll view-enter">
            <div className="page-head">
              <div>
                <h1>Tasks &amp; Follow-Ups</h1>
                <p>Track deadlines pulled from your emails alongside replies you are waiting on.</p>
              </div>
              <div className="seg-tabs">
                <button type="button" className={taskTab === 'todo' ? 'on' : ''} onClick={() => setTaskTab('todo')}>
                  To-Do ({pendingTasks.length})
                </button>
                <button type="button" className={taskTab === 'waiting' ? 'on' : ''} onClick={() => setTaskTab('waiting')}>
                  Waiting on Reply ({waitingList.length})
                </button>
              </div>
            </div>

            {taskTab === 'todo' ? (
              <>
                <form
                  className="inline-form"
                  onSubmit={async (e) => {
                    e.preventDefault()
                    if (!newTaskTitle.trim()) return
                    await api.createTask(newTaskTitle, newTaskDue)
                    setNewTaskTitle('')
                    setNewTaskDue('')
                    await refreshAll()
                  }}
                >
                  <input
                    type="text"
                    placeholder="Add a reminder..."
                    value={newTaskTitle}
                    onChange={(e) => setNewTaskTitle(e.target.value)}
                    required
                  />
                  <input
                    type="date"
                    aria-label="Due date"
                    value={/^\d{4}-\d{2}-\d{2}$/.test(newTaskDue) ? newTaskDue : ''}
                    onChange={(e) => setNewTaskDue(e.target.value)}
                  />
                  <button type="submit" className="btn primary">Add Task</button>
                </form>

                <div className="date-presets">
                  <span>Quick due date:</span>
                  {['Today', 'Tomorrow', 'Friday'].map((preset) => (
                    <button
                      key={preset}
                      type="button"
                      className={`preset-chip ${newTaskDue === preset ? 'on' : ''}`}
                      onClick={() => setNewTaskDue(newTaskDue === preset ? '' : preset)}
                    >
                      {preset}
                    </button>
                  ))}
                  {newTaskDue && (
                    <span className="chip amber">Selected: {newTaskDue}</span>
                  )}
                </div>

                {tasks.length === 0 ? (
                  <div className="empty-card">No tasks yet!</div>
                ) : (
                  <>
                    {activeUpcomingTasks.length > 0 && (
                      <section className="task-section">
                        <div className="task-section-head">
                          <h3>
                            Upcoming &amp; Active <span className="badge">{activeUpcomingTasks.length}</span>
                          </h3>
                        </div>
                        <div className="task-list-full">
                          {activeUpcomingTasks.map((t) => (
                            <div key={t.id} className="task-row-full">
                              <label>
                                <input
                                  type="checkbox"
                                  checked={false}
                                  onChange={() => void api.patchTask(t.id, 'done').then(refreshAll)}
                                />
                                <div>
                                  <span>{t.title}</span>
                                  {t.proof_quote && (
                                    <div className="muted" style={{ fontSize: '0.78rem', marginTop: 2 }}>
                                      {t.proof_source}: &ldquo;{cleanDisplayText(t.proof_quote)}&rdquo;
                                    </div>
                                  )}
                                </div>
                              </label>
                              <div className="task-meta">
                                {(t.due_at || t.due_text) && <CountdownBadge dueAt={t.due_at} fallbackText={t.due_text} />}
                                <button type="button" className="btn ghost" onClick={() => void api.deleteTask(t.id).then(refreshAll)}>
                                  &times;
                                </button>
                              </div>
                            </div>
                          ))}
                        </div>
                      </section>
                    )}

                    {overdueTasks.length > 0 && (
                      <section className="task-section">
                        <div className="task-section-head">
                          <h3>
                            Overdue <span className="badge amber">{overdueTasks.length}</span>
                          </h3>
                          <button
                            type="button"
                            className="btn ghost"
                            disabled={busy}
                            onClick={async () => {
                              setBusy(true)
                              try {
                                await Promise.all(overdueTasks.map((t) => api.deleteTask(t.id)))
                                setBanner(`Cleared ${overdueTasks.length} expired overdue tasks.`)
                                await refreshAll()
                              } finally {
                                setBusy(false)
                              }
                            }}
                          >
                            Clear Overdue
                          </button>
                        </div>
                        <div className="task-list-full">
                          {overdueTasks.map((t) => (
                            <div key={t.id} className="task-row-full">
                              <label>
                                <input
                                  type="checkbox"
                                  checked={false}
                                  onChange={() => void api.patchTask(t.id, 'done').then(refreshAll)}
                                />
                                <div>
                                  <span>{t.title}</span>
                                  {t.proof_quote && (
                                    <div className="muted" style={{ fontSize: '0.78rem', marginTop: 2 }}>
                                      {t.proof_source}: &ldquo;{cleanDisplayText(t.proof_quote)}&rdquo;
                                    </div>
                                  )}
                                </div>
                              </label>
                              <div className="task-meta">
                                {(t.due_at || t.due_text) && <CountdownBadge dueAt={t.due_at} fallbackText={t.due_text} />}
                                <button type="button" className="btn ghost" onClick={() => void api.deleteTask(t.id).then(refreshAll)}>
                                  &times;
                                </button>
                              </div>
                            </div>
                          ))}
                        </div>
                      </section>
                    )}

                    {completedTasks.length > 0 && (
                      <section className="task-section">
                        <div className="task-section-head">
                          <h3>
                            Completed <span className="badge emerald">{completedTasks.length}</span>
                          </h3>
                          <button
                            type="button"
                            className="link-btn"
                            onClick={() => setShowCompletedTasks((s) => !s)}
                          >
                            {showCompletedTasks ? 'Hide' : 'Show'}
                          </button>
                        </div>
                        {showCompletedTasks && (
                          <div className="task-list-full">
                            {completedTasks.map((t) => (
                              <div key={t.id} className="task-row-full done">
                                <label>
                                  <input
                                    type="checkbox"
                                    checked={true}
                                    onChange={() => void api.patchTask(t.id, 'pending').then(refreshAll)}
                                  />
                                  <div>
                                    <span>{t.title}</span>
                                  </div>
                                </label>
                                <div className="task-meta">
                                  <button type="button" className="btn ghost" onClick={() => void api.deleteTask(t.id).then(refreshAll)}>
                                    &times;
                                  </button>
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </section>
                    )}
                  </>
                )}
              </>
            ) : (
              <div className="card-stack">
                {waitingList.length === 0 ? (
                  <div className="empty-card">No unanswered sent emails right now.</div>
                ) : (
                  waitingList.map((w) => (
                    <div key={w.id} className="mail-card">
                      <div className="mail-card-row">
                        <span className="sender-avatar" style={{ background: avatarColor(w.recipient_email || w.sender_email) }}>
                          {initials('', w.recipient_email || w.sender_email)}
                        </span>
                        <div className="mail-card-head">
                          <div className="mail-card-meta">
                            <strong>To: {w.recipient_email || w.sender_email}</strong>
                            <span className="dot-sep">&bull;</span>
                            <span>{formatFriendlyDate(w.received_at)}</span>
                          </div>
                          <h3>{w.subject}</h3>
                        </div>
                        <div className="btn-row">
                          <button
                            type="button"
                            className="btn soft-btn"
                            onClick={() => {
                              setSelected(w)
                              setReplyTone('followup')
                              setNav('inbox')
                              void api.draftReply(w.id, 'followup').then((r) => setReplyText(r.draft))
                            }}
                          >
                            Follow Up
                          </button>
                          <button
                            type="button"
                            className="btn ghost"
                            onClick={() => void api.patchEmail(w.id, { waiting_on_reply: false }).then(refreshAll)}
                          >
                            Resolved
                          </button>
                        </div>
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        )}

        {nav === 'cleaner' && (
          <div className="panel-scroll view-enter">
            <div className="page-head">
              <div>
                <h1>Clean Up Your Inbox</h1>
                <p>Unsubscribe or archive bulk newsletters by sender. Everything has instant Undo.</p>
              </div>
              {counts.noise > 0 && (
                <button type="button" className="btn gradient-btn" onClick={handleBulkArchiveNoise} disabled={busy}>
                  Clean All {counts.noise} Promotions
                </button>
              )}
            </div>

            <div className="cleaner-list">
              {noisySenders.length === 0 ? (
                <div className="empty-card">Your inbox is spotless — no bulk clutter left!</div>
              ) : (
                noisySenders.map((s) => (
                  <div key={s.sender_email} className="cleaner-row">
                    <span className="sender-avatar" style={{ background: avatarColor(s.sender_email) }}>
                      {initials(s.sender_name, s.sender_email)}
                    </span>
                    <div className="cleaner-info">
                      <div className="cleaner-title">
                        <strong>{s.sender_name}</strong>
                        <span className="chip">{s.count} emails</span>
                        {s.trackers_blocked > 0 && <span className="chip emerald">🛡 {s.trackers_blocked} trackers</span>}
                      </div>
                      <div className="cleaner-samples">{s.latest_subject}</div>
                    </div>
                    <div className="btn-row">
                      {s.unsubscribe_url?.startsWith('http') && (
                        <a href={s.unsubscribe_url} target="_blank" rel="noreferrer" className="btn soft-btn">
                          Unsubscribe
                        </a>
                      )}
                      <button
                        type="button"
                        className="btn primary"
                        onClick={() => void handleArchiveSender(s.sender_email)}
                        disabled={busy}
                      >
                        Archive ({s.count})
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        )}

        {nav === 'ask' && (
          <div className="panel-scroll view-enter">
            <div className="ask-shell">
              <div className="page-head">
                <div>
                  <h1>Ask Your Inbox</h1>
                  <p>Search questions naturally across your emails, deadlines, and PDF attachments.</p>
                </div>
              </div>
              <form className="inline-form" onSubmit={handleAsk}>
                <input
                  type="text"
                  placeholder="e.g. When is my internship test or utility bill due?"
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  required
                />
                <button type="submit" className="btn primary" disabled={askBusy}>
                  {askBusy ? 'Searching...' : 'Ask'}
                </button>
              </form>

              {!askAnswer && (
                <div className="ask-prompts-grid">
                  {ASK_SUGGESTIONS.map((s) => (
                    <button
                      key={s.prompt}
                      type="button"
                      className="ask-prompt-card"
                      disabled={askBusy}
                      onClick={() => void runAskQuery(s.prompt)}
                    >
                      <strong>{s.title}</strong>
                      <span>{s.subtitle}</span>
                    </button>
                  ))}
                </div>
              )}

              {askAnswer && (
                <div className="ask-result">
                  <div className="ask-answer">{cleanDisplayText(askAnswer.answer)}</div>
                  {askAnswer.citations.length > 0 && (
                    <div className="citations">
                      <strong>Matched Emails (click to open):</strong>
                      <div className="citation-list">
                        {askAnswer.citations.map((c) => (
                          <button
                            key={c.id}
                            type="button"
                            className="citation-chip"
                            onClick={() => void openEmailById(c.id)}
                          >
                            {c.subject} &mdash; <em>{c.sender}</em>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}

        {nav === 'settings' && (
          <div className="panel-scroll view-enter">
            <div className="page-head">
              <div>
                <button type="button" className="link-btn subtle-link" onClick={() => setNav('overview')}>
                  &larr; Back to Overview
                </button>
                <h1 style={{ marginTop: 4 }}>Settings &amp; Connected Accounts</h1>
                <p>Manage mailboxes, AI analysis preferences, VIP sender rules, and privacy.</p>
              </div>
              <span className={`chip ${brief?.ai_enabled && !user.strict_local_privacy ? 'emerald' : 'violet'}`}>
                {user.strict_local_privacy
                  ? 'Strict Local Privacy Mode'
                  : brief?.ai_enabled
                    ? 'Gemini AI + Local NLP Active'
                    : 'Local NLP Engine ($0 Offline)'}
              </span>
            </div>
            <div className="connect-grid">
              <section className="box">
                <h3>Add Another Email (IMAP)</h3>
                <p className="muted" style={{ marginTop: 0, fontSize: '0.88rem' }}>
                  Connect Gmail, Outlook, Yahoo, or Zoho using an App Password.
                </p>
                <form className="stack-form" onSubmit={handleConnectImap}>
                  <input type="email" placeholder="Email address" value={imapEmail} onChange={(e) => setImapEmail(e.target.value)} required />
                  <input type="password" placeholder="App Password" value={imapPass} onChange={(e) => setImapPass(e.target.value)} required />
                  <div className="row-2">
                    <input type="text" placeholder="Auto-detected IMAP host" value={imapHost} onChange={(e) => setImapHost(e.target.value)} />
                    <input type="number" value={imapPort} onChange={(e) => setImapPort(Number(e.target.value))} required />
                  </div>
                  <button type="submit" className="btn primary" disabled={busy}>Connect Email</button>
                </form>
              </section>

              <section className="box">
                <div className="box-head-row">
                  <h3>Import Archive &amp; Quick Tools</h3>
                </div>
                <p className="muted" style={{ marginTop: 0, fontSize: '0.88rem' }}>
                  Add another email via App Password, re-run smart triage, or upload an offline .mbox / .eml export.
                </p>
                <div className="btn-row" style={{ marginBottom: 14 }}>
                  <button
                    type="button"
                    className="btn primary"
                    onClick={() => {
                      setError(null)
                      setConnectTab('gmail')
                      setConnectModalOpen(true)
                    }}
                  >
                    + Add Email to Track
                  </button>
                  <button
                    type="button"
                    className="btn soft-btn"
                    disabled={busy}
                    onClick={async () => {
                      setBusy(true)
                      try {
                        const r = await api.reanalyze()
                        setBanner(`Refreshed summaries & countdowns for ${r.updated} emails.`)
                        await refreshAll()
                      } finally {
                        setBusy(false)
                      }
                    }}
                  >
                    Refresh All Summaries
                  </button>
                </div>
                <label className="drop-btn" style={{ marginTop: 'auto' }}>
                  Choose .mbox, .eml, or .zip
                  <input
                    type="file"
                    accept=".mbox,.eml,.zip"
                    hidden
                    onChange={(e) => {
                      const f = e.target.files?.[0]
                      if (f) void handleUploadArchive(f)
                    }}
                  />
                </label>
              </section>

              <section className="box">
                <h3>VIP &amp; Mute Sender Rules</h3>
                <form
                  className="inline-form"
                  onSubmit={async (e) => {
                    e.preventDefault()
                    if (!rulePattern.trim()) return
                    await api.addRule(rulePattern, ruleType)
                    setRulePattern('')
                    await refreshAll()
                  }}
                >
                  <input
                    type="text"
                    placeholder="Sender email or keyword"
                    value={rulePattern}
                    onChange={(e) => setRulePattern(e.target.value)}
                    required
                  />
                  <select value={ruleType} onChange={(e) => setRuleType(e.target.value as RuleType)}>
                    <option value="always_urgent">Always Important</option>
                    <option value="always_mute">Always Mute</option>
                  </select>
                  <button type="submit" className="btn primary">Add</button>
                </form>
                <div className="rules-list">
                  {rules.map((r) => (
                    <div key={r.id} className="rule-chip">
                      <span>{r.match_pattern} ({r.rule_type === 'always_urgent' ? 'VIP' : 'Muted'})</span>
                      <button type="button" onClick={() => void api.deleteRule(r.id).then(refreshAll)}>&times;</button>
                    </div>
                  ))}
                </div>
              </section>

              <section className="box danger-box">
                <div className="box-head-row">
                  <h3>Connected Mailboxes ({accounts.length})</h3>
                  <button
                    type="button"
                    className="btn soft-btn"
                    onClick={() => {
                      setError(null)
                      setConnectTab('gmail')
                      setConnectModalOpen(true)
                    }}
                  >
                    + Add Inbox
                  </button>
                </div>
                <div className="acc-list">
                  {accounts.length === 0 ? (
                    <p className="muted" style={{ fontSize: '0.86rem' }}>No mailboxes connected yet.</p>
                  ) : (
                    accounts.map((a) => (
                      <div key={a.id} className="acc-row">
                        <div>
                          <strong>{a.email_address}</strong>
                          <span className="muted"> ({a.synced_count} synced)</span>
                        </div>
                        <button
                          type="button"
                          className="btn ghost"
                          disabled={busy}
                          onClick={() => requestRemoveAccount(a.id, a.email_address)}
                        >
                          Remove
                        </button>
                      </div>
                    ))
                  )}
                </div>
        <button
          type="button"
          className="btn danger"
          style={{ marginTop: 14 }}
          onClick={() => setPendingConfirm({ kind: 'wipe' })}
        >
          Delete All My Data
        </button>
      </section>
    </div>
  </div>
)}
      </main>

      {connectModalOpen && (
        <div
          className="modal-overlay"
          onClick={() => {
            setConnectModalOpen(false)
          }}
        >
          <div className="modal-card auth-card connect-modal-card" onClick={(e) => e.stopPropagation()}>
            <button
              type="button"
              className="icon-close auth-close"
              aria-label="Close"
              onClick={() => {
                setConnectModalOpen(false)
              }}
            >
              &times;
            </button>

            <div className="auth-header connect-header">
              <div className="logo auth-logo sm-logo">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2.2">
                  <rect x="3" y="5" width="18" height="14" rx="2" />
                  <path d="m3 7 9 6 9-6" />
                </svg>
              </div>
              <h2>Track an Email</h2>
              <p>Connect your inbox to organize emails &amp; deadlines automatically</p>
            </div>

            <div className="modal-body auth-body">
              {error && <div className="alert error in-modal">{error}</div>}

              <div className="provider-tabs">
                <button
                  type="button"
                  className={connectTab === 'gmail' ? 'active' : ''}
                  onClick={() => {
                    setConnectTab('gmail')
                    setError(null)
                  }}
                >
                  Gmail
                </button>
                <button
                  type="button"
                  className={connectTab === 'imap' ? 'active' : ''}
                  onClick={() => {
                    setConnectTab('imap')
                    setError(null)
                  }}
                >
                  Outlook / Work
                </button>
                <button
                  type="button"
                  className={connectTab === 'archive' ? 'active' : ''}
                  onClick={() => {
                    setConnectTab('archive')
                    setError(null)
                  }}
                >
                  Upload File
                </button>
              </div>

              {connectTab === 'gmail' && (
                <form className="stack-form" onSubmit={handleConnectImap}>
                  <div className="app-code-bar">
                    <div>
                      <strong>Gmail App Password</strong>
                      <span>Use a 16-digit Google App Password</span>
                    </div>
                    <div className="app-code-actions">
                      <button
                        type="button"
                        className="btn ghost xs-btn"
                        onClick={() => setShowGmailHelp((h) => !h)}
                      >
                        {showGmailHelp ? 'Hide' : 'How?'}
                      </button>
                      <a
                        href="https://myaccount.google.com/apppasswords"
                        target="_blank"
                        rel="noreferrer"
                        className="btn soft-btn xs-btn"
                      >
                        Get Code &#8599;
                      </a>
                    </div>
                  </div>

                  {showGmailHelp && (
                    <ol className="mini-guide-list">
                      <li>Turn on <b>2-Step Verification</b> in your Google Account.</li>
                      <li>Click <b>Get Code &#8599;</b> above, type <b>MailBook</b>, and click Create.</li>
                      <li>Copy &amp; paste the 16-character code below (spaces auto-removed).</li>
                    </ol>
                  )}

                  <div className="field">
                    <label htmlFor="cn-gmail">Gmail Address</label>
                    <input
                      id="cn-gmail"
                      type="email"
                      required
                      placeholder="you@gmail.com or college email"
                      value={imapEmail}
                      onChange={(e) => setImapEmail(e.target.value)}
                    />
                  </div>
                  <div className="field">
                    <div className="field-label-row">
                      <label htmlFor="cn-gmail-pass">16-Character Code</label>
                      <span className={`char-pill ${gmailCodeLen === 16 ? 'ok' : ''}`}>
                        {gmailCodeLen === 16 ? '✓ Ready' : `${gmailCodeLen} / 16`}
                      </span>
                    </div>
                    <div className="pass-input-wrap">
                      <input
                        id="cn-gmail-pass"
                        type={imapPassShow ? 'text' : 'password'}
                        required
                        placeholder="xxxx xxxx xxxx xxxx"
                        value={imapPass}
                        onChange={(e) => setImapPass(e.target.value)}
                      />
                      <button
                        type="button"
                        className="pass-eye-btn"
                        onClick={() => setImapPassShow((s) => !s)}
                      >
                        {imapPassShow ? 'Hide' : 'Show'}
                      </button>
                    </div>
                  </div>
                  <button type="submit" className="btn primary full auth-submit-btn" disabled={busy}>
                    {busy ? 'Connecting...' : 'Connect & Start Tracking'}
                  </button>
                  <p className="vault-note">Encrypted &amp; private &mdash; remove anytime.</p>
                </form>
              )}

              {connectTab === 'imap' && (
                <form className="stack-form" onSubmit={handleConnectImap}>
                  <div className="field">
                    <label htmlFor="cn-imap-email">Email Address</label>
                    <input
                      id="cn-imap-email"
                      type="email"
                      required
                      placeholder="you@outlook.com or name@company.com"
                      value={imapEmail}
                      onChange={(e) => setImapEmail(e.target.value)}
                    />
                  </div>
                  <div className="field">
                    <div className="field-label-row">
                      <label htmlFor="cn-imap-pass">Password or App Password</label>
                      <button
                        type="button"
                        className="link-btn subtle-link"
                        onClick={() => setShowOnboardServer((s) => !s)}
                      >
                        {showOnboardServer ? 'Hide server' : 'Server settings'}
                      </button>
                    </div>
                    <div className="pass-input-wrap">
                      <input
                        id="cn-imap-pass"
                        type={imapPassShow ? 'text' : 'password'}
                        required
                        placeholder="Enter email password"
                        value={imapPass}
                        onChange={(e) => setImapPass(e.target.value)}
                      />
                      <button
                        type="button"
                        className="pass-eye-btn"
                        onClick={() => setImapPassShow((s) => !s)}
                      >
                        {imapPassShow ? 'Hide' : 'Show'}
                      </button>
                    </div>
                  </div>
                  {showOnboardServer && (
                    <div className="row-2">
                      <div className="field">
                        <label>IMAP Server</label>
                        <input
                          type="text"
                          placeholder="imap.yourdomain.com"
                          value={imapHost}
                          onChange={(e) => setImapHost(e.target.value)}
                        />
                      </div>
                      <div className="field">
                        <label>Port</label>
                        <input
                          type="number"
                          value={imapPort}
                          onChange={(e) => setImapPort(Number(e.target.value))}
                          required
                        />
                      </div>
                    </div>
                  )}
                  <button type="submit" className="btn primary full" disabled={busy}>
                    {busy ? 'Verifying & Syncing...' : 'Connect & Start Tracking'}
                  </button>
                </form>
              )}

              {connectTab === 'archive' && (
                <div className="stack-form">
                  <p className="muted" style={{ margin: 0, fontSize: '0.88rem', lineHeight: 1.5 }}>
                    Analyze an exported Gmail Takeout <code>.mbox</code>, <code>.eml</code>, or <code>.zip</code> file
                    offline with zero credentials saved.
                  </p>
                  <label className="drop-btn">
                    {busy ? 'Parsing Emails & PDFs...' : 'Choose .mbox, .eml, or .zip File'}
                    <input
                      type="file"
                      accept=".mbox,.eml,.zip"
                      hidden
                      disabled={busy}
                      onChange={(e) => {
                        const f = e.target.files?.[0]
                        if (f) void handleUploadArchive(f)
                      }}
                    />
                  </label>
                </div>
              )}

              <div className="auth-footer">
                <button
                  type="button"
                  className="skip-btn"
                  onClick={() => {
                    setConnectModalOpen(false)
                  }}
                >
                  Skip for now
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {pendingConfirm && (
        <div
          className="modal-overlay"
          onClick={() => {
            if (!busy) setPendingConfirm(null)
          }}
        >
          <div className="modal-card confirm-modal" onClick={(e) => e.stopPropagation()}>
            <div className="confirm-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2.2">
                <path d="M3 6h18" />
                <path d="M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2" />
                <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
                <path d="M10 11v6M14 11v6" />
              </svg>
            </div>
            <h3>
              {pendingConfirm.kind === 'wipe' ? 'Delete all MailBook data?' : 'Remove this inbox?'}
            </h3>
            {pendingConfirm.kind === 'account' && (
              <div className="confirm-target">{pendingConfirm.emailAddress}</div>
            )}
            <p>
              {pendingConfirm.kind === 'wipe'
                ? 'All synced emails, tasks, VIP rules, and saved credentials will be permanently deleted from MailBook.'
                : 'This disconnects the inbox from MailBook and deletes its synced messages and saved App Password. Your real email account stays untouched.'}
            </p>
            <div className="confirm-actions">
              <button
                type="button"
                className="btn ghost"
                disabled={busy}
                onClick={() => setPendingConfirm(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn danger-solid"
                disabled={busy}
                onClick={() => void executeConfirmedAction()}
              >
                {busy
                  ? 'Removing...'
                  : pendingConfirm.kind === 'wipe'
                    ? 'Yes, Delete Everything'
                    : 'Yes, Remove Inbox'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
