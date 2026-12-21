import { useEffect, useRef, useState } from 'react'
import type { User } from '../api/types'
import type { ThemePref } from '../hooks/useTheme'

interface Props {
  user: User | null
  theme: ThemePref
  searchQuery?: string
  onSearchChange?: (q: string) => void
  onLogoClick?: () => void
  onTheme: () => void
  onOpenLogin: () => void
  onLogout: () => void
  onTogglePrivacy: (strict: boolean) => void
  onOpenSettings?: () => void
  onDownloadPdf: () => void
}

export function TopBar({
  user,
  theme,
  searchQuery = '',
  onSearchChange,
  onLogoClick,
  onTheme,
  onOpenLogin,
  onLogout,
  onTogglePrivacy,
  onOpenSettings,
  onDownloadPdf,
}: Props) {
  const [menuOpen, setMenuOpen] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!menuOpen) return
    const close = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false)
      }
    }
    window.addEventListener('mousedown', close)
    return () => window.removeEventListener('mousedown', close)
  }, [menuOpen])

  const themeLabel = theme === 'system' ? 'Auto' : theme === 'light' ? 'Light' : 'Dark'
  const firstName = (user?.name || user?.email.split('@')[0] || 'User').split(' ')[0]

  return (
    <header className="topbar">
      <div
        className={`brand ${onLogoClick ? 'clickable' : ''}`}
        onClick={onLogoClick}
        role={onLogoClick ? 'button' : undefined}
        tabIndex={onLogoClick ? 0 : undefined}
      >
        <span className="logo" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" strokeWidth="2.2">
            <rect x="3" y="5" width="18" height="14" rx="2.5" />
            <path d="m3 7 9 6 9-6" />
          </svg>
        </span>
        <span className="brand-name">MailBook</span>
      </div>

      {user && onSearchChange ? (
        <div className="top-search-wrap">
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2">
            <circle cx="11" cy="11" r="7" />
            <path d="m20 20-3.5-3.5" />
          </svg>
          <input
            type="search"
            placeholder="Search emails, senders, or PDFs..."
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
          />
          {searchQuery && (
            <button
              type="button"
              className="search-clear-btn"
              onClick={() => onSearchChange('')}
              aria-label="Clear search"
            >
              &times;
            </button>
          )}
        </div>
      ) : (
        <nav className="topnav" aria-label="Main">
          <a href="#why-different">Features</a>
          <a href="#how-it-works">How it works</a>
          <a href="#faq">FAQ</a>
        </nav>
      )}

      <div className="topbar-actions">
        {user ? (
          <>
            <button type="button" className="btn soft-btn" onClick={onDownloadPdf} title="Download Brief PDF">
              <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2">
                <path d="M12 3v12m0 0-4-4m4 4 4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />
              </svg>
              <span>Brief PDF</span>
            </button>

            <div className="profile-wrap" ref={menuRef}>
              <button
                type="button"
                className={`user-chip ${menuOpen ? 'open' : ''}`}
                onClick={() => setMenuOpen(!menuOpen)}
              >
                <span className="avatar">{firstName[0].toUpperCase()}</span>
                <span className="uname">{firstName}</span>
                <svg viewBox="0 0 20 20" width="14" height="14" fill="currentColor" opacity="0.6">
                  <path d="M5.5 7.5 10 12l4.5-4.5" stroke="currentColor" strokeWidth="1.8" fill="none" strokeLinecap="round" />
                </svg>
              </button>

              {menuOpen && (
                <div className="profile-popover">
                  <div className="pop-head">
                    <strong>{user.name || firstName}</strong>
                    <span>{user.email}</span>
                  </div>
                  <div className="pop-item toggle-row" onClick={() => onTogglePrivacy(!user.strict_local_privacy)}>
                    <div>
                      <strong>Strict Local Privacy</strong>
                      <small>Keep all processing on-server</small>
                    </div>
                    <span className={`switch-dot ${user.strict_local_privacy ? 'on' : ''}`} />
                  </div>
                  {onOpenSettings && (
                    <button
                      type="button"
                      className="pop-item"
                      onClick={() => {
                        setMenuOpen(false)
                        onOpenSettings()
                      }}
                    >
                      Accounts &amp; Rules
                    </button>
                  )}
                  <button
                    type="button"
                    className="pop-item danger-text"
                    onClick={() => {
                      setMenuOpen(false)
                      onLogout()
                    }}
                  >
                    Sign out
                  </button>
                </div>
              )}
            </div>
          </>
        ) : (
          <button type="button" className="btn primary" onClick={onOpenLogin}>
            Sign in with Email
          </button>
        )}

        <button type="button" className="btn icon-btn" onClick={onTheme} title={`Theme: ${themeLabel}`}>
          {theme === 'light' ? '☀' : theme === 'dark' ? '☾' : '◐'}
        </button>
      </div>
    </header>
  )
}
