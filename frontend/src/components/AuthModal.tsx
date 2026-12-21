import { useEffect, useState, type FormEvent } from 'react'
import type { LoginTab } from '../hooks/useAuth'

interface Props {
  open: boolean
  initialTab: LoginTab
  externalError?: string | null
  onClose: () => void
  onRegister: (payload: { name: string; email: string; password: string }) => Promise<void>
  onLogin: (payload: { email: string; password: string }) => Promise<void>
  onArchiveLogin: (file: File, emailAddress?: string) => Promise<void>
}

export function AuthModal({
  open,
  initialTab,
  externalError,
  onClose,
  onRegister,
  onLogin,
  onArchiveLogin,
}: Props) {
  const [tab, setTab] = useState<LoginTab>(initialTab)
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPass, setShowPass] = useState(false)

  const [archiveEmail, setArchiveEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (open) {
      setTab(initialTab)
      setError(externalError || null)
    }
  }, [open, initialTab, externalError])

  if (!open) return null

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    setBusy(true)
    try {
      if (tab === 'signup') {
        await onRegister({ name, email, password })
      } else {
        await onLogin({ email, password })
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed')
    } finally {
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
      <div className="modal-card auth-card" onClick={(e) => e.stopPropagation()}>
        <button type="button" className="icon-close auth-close" onClick={onClose} aria-label="Close">
          &times;
        </button>

        <div className="auth-header">
          <div className="logo auth-logo">
            <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2.2">
              <rect x="3" y="5" width="18" height="14" rx="2" />
              <path d="m3 7 9 6 9-6" />
            </svg>
          </div>
          <h2>
            {tab === 'archive'
              ? 'Open Mail Archive'
              : tab === 'signup'
                ? 'Create your MailBook account'
                : 'Welcome back'}
          </h2>
          <p>
            {tab === 'archive'
              ? 'Analyze an offline .mbox, .eml, or .zip export'
              : tab === 'signup'
                ? 'One account to track all your email inboxes & deadlines'
                : 'Sign in to access your connected inboxes & tasks'}
          </p>
        </div>

        <div className="modal-body auth-body">
          {error && <div className="alert error in-modal">{error}</div>}

          {tab !== 'archive' ? (
            <>
              <div className="auth-seg-toggle">
                <button
                  type="button"
                  className={tab === 'login' ? 'active' : ''}
                  onClick={() => {
                    setTab('login')
                    setError(null)
                  }}
                >
                  Log in
                </button>
                <button
                  type="button"
                  className={tab === 'signup' ? 'active' : ''}
                  onClick={() => {
                    setTab('signup')
                    setError(null)
                  }}
                >
                  Sign up
                </button>
              </div>

              <form className="stack-form" onSubmit={handleSubmit}>
                {tab === 'signup' && (
                  <div className="field">
                    <label htmlFor="mb-name">Full Name</label>
                    <input
                      id="mb-name"
                      type="text"
                      required
                      autoComplete="name"
                      placeholder="e.g. Jaul Haq"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                    />
                  </div>
                )}

                <div className="field">
                  <label htmlFor="mb-email">Email Address</label>
                  <input
                    id="mb-email"
                    type="email"
                    required
                    autoComplete="email"
                    placeholder="you@example.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                </div>

                <div className="field">
                  <div className="field-label-row">
                    <label htmlFor="mb-pass">Password</label>
                    {tab === 'signup' && <span className="hint-sm">Min 6 characters</span>}
                  </div>
                  <div className="pass-input-wrap">
                    <input
                      id="mb-pass"
                      type={showPass ? 'text' : 'password'}
                      required
                      minLength={tab === 'signup' ? 6 : 1}
                      autoComplete={tab === 'signup' ? 'new-password' : 'current-password'}
                      placeholder={tab === 'signup' ? 'Create a strong password' : 'Enter your password'}
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                    />
                    <button
                      type="button"
                      className="pass-eye-btn"
                      onClick={() => setShowPass((p) => !p)}
                      aria-label={showPass ? 'Hide password' : 'Show password'}
                    >
                      {showPass ? 'Hide' : 'Show'}
                    </button>
                  </div>
                </div>

                <button type="submit" className="btn primary full auth-submit-btn" disabled={busy}>
                  {busy
                    ? tab === 'signup'
                      ? 'Creating account...'
                      : 'Signing in...'
                    : tab === 'signup'
                      ? 'Create Account'
                      : 'Log in'}
                </button>
              </form>

              <div className="auth-switch-hint">
                {tab === 'login' ? (
                  <span>
                    New to MailBook?{' '}
                    <button
                      type="button"
                      className="link-btn"
                      onClick={() => {
                        setTab('signup')
                        setError(null)
                      }}
                    >
                      Create an account
                    </button>
                  </span>
                ) : (
                  <span>
                    Already have an account?{' '}
                    <button
                      type="button"
                      className="link-btn"
                      onClick={() => {
                        setTab('login')
                        setError(null)
                      }}
                    >
                      Log in
                    </button>
                  </span>
                )}
              </div>

              <div className="auth-footer">
                <button
                  type="button"
                  className="link-btn subtle-link"
                  onClick={() => {
                    setTab('archive')
                    setError(null)
                  }}
                >
                  Have a .mbox or .eml file? Open offline &rarr;
                </button>
              </div>
            </>
          ) : (
            <div className="stack-form">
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
              <div className="auth-footer">
                <button
                  type="button"
                  className="link-btn subtle-link"
                  onClick={() => {
                    setTab('login')
                    setError(null)
                  }}
                >
                  &larr; Back to Log in / Sign up
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
