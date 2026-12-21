import { useState } from 'react'
import { api } from './api/client'
import { AuthModal } from './components/AuthModal'
import { TopBar } from './components/TopBar'
import { useAuth } from './hooks/useAuth'
import { useTheme } from './hooks/useTheme'
import { Landing } from './pages/Landing'
import { Workspace, type NavView } from './pages/Workspace'

export default function App() {
  const [theme, cycleTheme] = useTheme()
  const auth = useAuth()
  const [nav, setNav] = useState<NavView>('overview')
  const [globalSearch, setGlobalSearch] = useState('')

  const handleGlobalSearch = (q: string) => {
    setGlobalSearch(q)
    if (q.trim() && nav !== 'inbox') {
      setNav('inbox')
    }
  }

  return (
    <div className="app-shell">
      <TopBar
        user={auth.user}
        theme={theme}
        searchQuery={globalSearch}
        onSearchChange={handleGlobalSearch}
        onLogoClick={() => {
          setGlobalSearch('')
          setNav('overview')
        }}
        onTheme={cycleTheme}
        onOpenLogin={() => auth.openLogin('login')}
        onLogout={() => void auth.logout()}
        onTogglePrivacy={(v) => void auth.toggleStrictPrivacy(v)}
        onOpenSettings={() => setNav('settings')}
        onDownloadPdf={() => void api.downloadBriefPdf()}
      />

      {auth.user ? (
        <Workspace
          user={auth.user}
          nav={nav}
          setNav={setNav}
          globalSearch={globalSearch}
          onWipeAccount={() => void auth.wipeAccount()}
        />
      ) : (
        <Landing
          onLogin={() => auth.openLogin('signup')}
          onArchive={() => auth.openLogin('archive')}
        />
      )}

      <AuthModal
        open={auth.modalOpen}
        initialTab={auth.modalTab}
        externalError={auth.oauthError}
        onClose={auth.closeModal}
        onRegister={auth.registerAccount}
        onLogin={auth.loginAccount}
        onArchiveLogin={auth.loginWithArchive}
      />
    </div>
  )
}
