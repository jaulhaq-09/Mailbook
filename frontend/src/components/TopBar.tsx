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
        className={`brand ${user ? 'brand-sidebar-slot' : ''} ${onLogoClick ? 'clickable' : ''}`}
        onClick={onLogoClick}
        role={onLogoClick ? 'button' : undefined}
        tabIndex={onLogoClick ? 0 : undefined}
      >
        <span className="logo" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2.2">
            <rect x="3" y="5" width="18" height="14" rx="2.5" />
            <path d="m3 7 9 6 9-6" />
          </svg>
        </span>
        <span className="brand-name">MailBook</span>
      </div>

      {user && onSearchChange ? (
        <div className="top-search-wrap">
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2">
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
                  <span className="avatar lg">{firstName[0].toUpperCase()}</span>
                  <div className="pop-head-meta">
                    <strong>{user.name || firstName}</strong>
                    <span>{user.email}</span>
                  </div>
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
                    <span className="pop-item-label">
                      <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2">
                        <circle cx="12" cy="12" r="3" />
                        <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.77 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
                      </svg>
                      Settings &amp; Mailboxes
                    </span>
                  </button>
                )}

                <button
                  type="button"
                  className="pop-item"
                  onClick={() => {
                    setMenuOpen(false)
                    onDownloadPdf()
                  }}
                >
                  <span className="pop-item-label">
                    <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2">
                      <path d="M12 3v12m0 0-4-4m4 4 4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" />
                    </svg>
                    Export Action Brief (PDF)
                  </span>
                </button>

                <button type="button" className="pop-item" onClick={onTheme}>
                  <span className="pop-item-label">
                    <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2">
                      <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
                    </svg>
                    Appearance
                  </span>
                  <span className="pop-pill">{themeLabel}</span>
                </button>

                <div className="pop-item toggle-row" onClick={() => onTogglePrivacy(!user.strict_local_privacy)}>
                  <div>
                    <strong>Strict Local Privacy</strong>
                    <small>Keep all AI analysis offline</small>
                  </div>
                  <span className={`switch-dot ${user.strict_local_privacy ? 'on' : ''}`} />
                </div>

                <button
                  type="button"
                  className="pop-item danger-text"
                  onClick={() => {
                    setMenuOpen(false)
                    onLogout()
                  }}
                >
                  <span className="pop-item-label">
                    <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2">
                      <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                      <polyline points="16 17 21 12 16 7" />
                      <line x1="21" y1="12" x2="9" y2="12" />
                    </svg>
                    Sign out
                  </span>
                </button>
              </div>
            )}
          </div>
        ) : (
          <>
            <button type="button" className="btn primary" onClick={onOpenLogin}>
              Sign in
            </button>
            <button type="button" className="btn icon-btn" onClick={onTheme} title={`Theme: ${themeLabel}`}>
              {theme === 'light' ? '☀' : theme === 'dark' ? '☾' : '◐'}
            </button>
          </>
        )}
      </div>
    </header>
  )
}
