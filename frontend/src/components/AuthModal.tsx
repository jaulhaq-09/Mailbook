import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { api } from '../api/client'
import type { LoginTab } from '../hooks/useAuth'

interface Props {
  open: boolean
  initialTab: LoginTab
  externalError?: string | null
  onClose: () => void
  onEmailLogin: (payload: {
    email_address: string
    password: string
    imap_host?: string
    imap_port?: number
  }) => Promise<void>
  onArchiveLogin: (file: File, emailAddress?: string) => Promise<void>
}

const DOMAIN_HINTS: Record<string, string> = {
  'gmail.com': 'imap.gmail.com',
  'googlemail.com': 'imap.gmail.com',
  'outlook.com': 'outlook.office365.com',
  'hotmail.com': 'outlook.office365.com',
  'live.com': 'outlook.office365.com',
  'yahoo.com': 'imap.mail.yahoo.com',
  'zoho.com': 'imap.zoho.com',
  'zohomail.in': 'imap.zoho.in',
  'icloud.com': 'imap.mail.me.com',
}

export function AuthModal({
  open,
  initialTab,
  externalError,
  onClose,
  onEmailLogin,
  onArchiveLogin,
}: Props) {
  const [tab, setTab] = useState<LoginTab>(initialTab)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [customHost, setCustomHost] = useState('')
  const [imapPort, setImapPort] = useState(993)
  const [showServer, setShowServer] = useState(false)

  const [archiveEmail, setArchiveEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (open) {
      setTab(initialTab)
      setError(externalError || null)
    }
  }, [open, initialTab, externalError])

  const detectedHost = useMemo(() => {
    const domain = email.trim().toLowerCase().split('@')[1]
    if (!domain) return ''
    return DOMAIN_HINTS[domain] || `imap.${domain}`
  }, [email])

  if (!open) return null

  const handleImapSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      await onEmailLogin({
        email_address: email,
        password,
        imap_host: customHost.trim() || undefined,
        imap_port: Number(imapPort),
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Email sign-in failed')
    } finally {
      setBusy(false)
    }
  }

  const handleGoogleClick = async () => {
    setError(null)
    setBusy(true)
    try {
      const res = await api.gmailLoginUrl()
      window.location.href = res.url
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Google OAuth not configured')
      setBusy(false)
    }
  }

  const handleArchiveChange = async (file: File) => {
    setError(null)
    setBusy(true)
    try {
      await onArchiveLogin(file, archiveEmail)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not read mail archive')
      setBusy(false)
    }
  }

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <div>
            <strong>Sign in to MailBook</strong>
            <span className="modal-sub">Connect your email directly — no separate password needed</span>
          </div>
          <button type="button" className="icon-close" onClick={onClose} aria-label="Close">
            &times;
          </button>
        </div>

        <div className="modal-tabs-bar">
          <button
            type="button"
            className={tab === 'imap' ? 'active' : ''}
            onClick={() => {
              setTab('imap')
              setError(null)
            }}
          >
            Email &amp; Password
          </button>
          <button
            type="button"
            className={tab === 'google' ? 'active' : ''}
            onClick={() => {
              setTab('google')
              setError(null)
            }}
          >
            Google OAuth
          </button>
          <button
            type="button"
            className={tab === 'archive' ? 'active' : ''}
            onClick={() => {
              setTab('archive')
              setError(null)
            }}
          >
            .mbox / .eml File
          </button>
        </div>

        <div className="modal-body">
          {error && <div className="alert error in-modal">{error}</div>}

          {tab === 'imap' && (
            <form className="stack-form" onSubmit={handleImapSubmit}>
              <div className="field">
                <label htmlFor="mb-email">Your Email Address</label>
                <input
                  id="mb-email"
                  type="email"
                  required
                  autoComplete="email"
                  placeholder="you@gmail.com or name@company.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
                {detectedHost && (
                  <span className="detected-host">
                    Server: <strong>{customHost || detectedHost}</strong>{' '}
                    <button type="button" className="link-btn" onClick={() => setShowServer(!showServer)}>
                      {showServer ? 'Hide' : 'Change'}
                    </button>
                  </span>
                )}
              </div>

              <div className="field">
                <label htmlFor="mb-pass">App Password / Email Password</label>
                <input
                  id="mb-pass"
                  type="password"
                  required
                  autoComplete="current-password"
                  placeholder="16-character App Password (recommended)"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
                <span className="hint-sm">
                  For Gmail/Outlook with 2-Step Verification, create a quick App Password in Security settings.
                </span>
              </div>

              {showServer && (
                <div className="row-2">
                  <div className="field">
                    <label htmlFor="mb-host">IMAP Server</label>
                    <input
                      id="mb-host"
                      type="text"
                      placeholder={detectedHost || 'imap.yourdomain.com'}
                      value={customHost}
                      onChange={(e) => setCustomHost(e.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="mb-port">Port</label>
                    <input
                      id="mb-port"
                      type="number"
                      value={imapPort}
                      onChange={(e) => setImapPort(Number(e.target.value))}
                    />
                  </div>
                </div>
              )}

              <button type="submit" className="btn primary full" disabled={busy}>
                {busy ? 'Verifying & Syncing Inbox...' : 'Sign In & Track Emails'}
              </button>
            </form>
          )}

          {tab === 'google' && (
            <div className="stack-form">
              <p className="muted" style={{ margin: 0, fontSize: '0.9rem', lineHeight: 1.5 }}>
                Authenticate securely with Google to track your Gmail inbox, scan PDF attachments, block spy pixels,
                and clean promos in one click.
              </p>
              <button type="button" className="btn primary full" onClick={handleGoogleClick} disabled={busy}>
                {busy ? 'Redirecting to Google...' : 'Continue with Google (Gmail)'}
              </button>
              <p className="hint-sm">
                Self-hosting without Google Cloud OAuth keys? Switch to the <strong>Email &amp; Password</strong> tab and
                sign in using a Gmail App Password.
              </p>
            </div>
          )}

          {tab === 'archive' && (
            <div className="stack-form">
              <p className="muted" style={{ margin: 0, fontSize: '0.9rem', lineHeight: 1.5 }}>
                Want zero credentials stored? Drop a Google Takeout <code>.mbox</code>, <code>.eml</code>, or{' '}
                <code>.zip</code> export—just like Chatbook.
              </p>
              <div className="field">
                <label htmlFor="arch-email">Optional Label / Email</label>
                <input
                  id="arch-email"
                  type="email"
                  placeholder="Optional (e.g. me@gmail.com)"
                  value={archiveEmail}
                  onChange={(e) => setArchiveEmail(e.target.value)}
                />
              </div>
              <label className="drop-btn">
                {busy ? 'Parsing Archive & PDFs...' : 'Choose .mbox, .eml, or .zip File'}
                <input
                  type="file"
                  accept=".mbox,.eml,.zip"
                  hidden
                  disabled={busy}
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) void handleArchiveChange(f)
                  }}
                />
              </label>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
