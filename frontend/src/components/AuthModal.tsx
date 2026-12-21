import { useEffect, useState, type FormEvent } from 'react'
import { api } from '../api/client'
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

  const handleGoogleClick = async () => {
    setError(null)
    setBusy(true)
    try {
      const res = await api.gmailLoginUrl()
      window.location.href = res.url
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Google sign-in is not configured on this server.')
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
                : 'Sign in to MailBook'}
          </h2>
          <p>
            {tab === 'archive'
              ? 'Analyze a Gmail Takeout .mbox, .eml, or .zip offline'
              : 'Track your emails, deadlines & clean clutter in one workspace'}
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
                  <label htmlFor="mb-pass">Password</label>
                  <div className="pass-input-wrap">
                    <input
                      id="mb-pass"
                      type={showPass ? 'text' : 'password'}
                      required
                      minLength={tab === 'signup' ? 6 : 1}
                      autoComplete={tab === 'signup' ? 'new-password' : 'current-password'}
                      placeholder={tab === 'signup' ? 'At least 6 characters' : 'Enter your password'}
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

                <button type="submit" className="btn primary full" disabled={busy}>
                  {busy
                    ? tab === 'signup'
                      ? 'Creating account...'
                      : 'Signing in...'
                    : tab === 'signup'
                      ? 'Create Account'
                      : 'Log in'}
                </button>
              </form>

              <div className="auth-divider">
                <span>or</span>
              </div>

              <button type="button" className="google-auth-btn" onClick={handleGoogleClick} disabled={busy}>
                <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
                  <path
                    fill="#4285F4"
                    d="M23.52 12.27c0-.85-.08-1.68-.22-2.48H12v4.69h6.46a5.52 5.52 0 0 1-2.39 3.62v3.01h3.87c2.26-2.08 3.58-5.15 3.58-8.84z"
                  />
                  <path
                    fill="#34A853"
                    d="M12 24c3.24 0 5.95-1.07 7.94-2.9l-3.87-3.01c-1.07.72-2.45 1.15-4.07 1.15-3.13 0-5.78-2.11-6.73-4.96H1.27v3.11A12 12 0 0 0 12 24z"
                  />
                  <path
                    fill="#FBBC05"
                    d="M5.27 14.28A7.2 7.2 0 0 1 4.9 12c0-.79.14-1.56.37-2.28V6.61H1.27A12 12 0 0 0 0 12c0 1.94.46 3.77 1.27 5.39l4-3.11z"
                  />
                  <path
                    fill="#EA4335"
                    d="M12 4.76c1.76 0 3.34.61 4.59 1.8l3.44-3.44C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.27 6.61l4 3.11C6.22 6.87 8.87 4.76 12 4.76z"
                  />
                </svg>
                Continue with Google
              </button>

              <div className="auth-footer">
                <button
                  type="button"
                  className="link-btn subtle-link"
                  onClick={() => {
                    setTab('archive')
                    setError(null)
                  }}
                >
                  Have a .mbox or .eml export? Open offline &rarr;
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
