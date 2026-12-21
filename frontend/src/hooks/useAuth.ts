import { useCallback, useEffect, useState } from 'react'
import { api, getAuthToken, setAuthToken } from '../api/client'
import type { User } from '../api/types'

export type LoginTab = 'imap' | 'google' | 'archive'

export function useAuth() {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)
  const [modalOpen, setModalOpen] = useState(false)
  const [modalTab, setModalTab] = useState<LoginTab>('imap')
  const [oauthError, setOauthError] = useState<string | null>(null)

  useEffect(() => {
    // Check if returning from 1-step Google OAuth redirect (#/?oauth_code=...)
    const hash = window.location.hash
    const qIdx = hash.indexOf('?')
    if (qIdx !== -1) {
      const params = new URLSearchParams(hash.slice(qIdx + 1))
      const oauthCode = params.get('oauth_code')
      const gmailErr = params.get('gmail_error')
      window.history.replaceState(null, '', '#/')
      if (gmailErr) {
        setOauthError(gmailErr)
        setModalTab('google')
        setModalOpen(true)
        setLoading(false)
        return
      }
      if (oauthCode) {
        api
          .oauthExchange(oauthCode)
          .then((res) => {
            setAuthToken(res.token)
            setUser(res.user)
          })
          .catch((err) => {
            setOauthError(err instanceof Error ? err.message : 'Google sign-in failed')
            setModalOpen(true)
          })
          .finally(() => setLoading(false))
        return
      }
    }

    const token = getAuthToken()
    if (!token) {
      setLoading(false)
      return
    }
    api
      .getMe()
      .then((res) => setUser(res.user))
      .catch(() => {
        setAuthToken(null)
        setUser(null)
      })
      .finally(() => setLoading(false))
  }, [])

  const openLogin = useCallback((tab: LoginTab = 'imap') => {
    setOauthError(null)
    setModalTab(tab)
    setModalOpen(true)
  }, [])

  const closeModal = useCallback(() => setModalOpen(false), [])

  const loginWithEmail = useCallback(
    async (payload: { email_address: string; password: string; imap_host?: string; imap_port?: number }) => {
      const res = await api.emailLogin(payload)
      setAuthToken(res.token)
      setUser(res.user)
      setModalOpen(false)
    },
    []
  )

  const loginWithArchive = useCallback(async (file: File, emailAddress = '') => {
    const res = await api.archiveLogin(file, emailAddress)
    setAuthToken(res.token)
    setUser(res.user)
    setModalOpen(false)
  }, [])

  const toggleStrictPrivacy = useCallback(async (strict: boolean) => {
    const res = await api.updateProfile({ strict_local_privacy: strict })
    setUser(res.user)
  }, [])

  const logout = useCallback(async () => {
    setModalOpen(false)
    try {
      await api.logout()
    } catch {
      /* ignore */
    }
    setAuthToken(null)
    setUser(null)
  }, [])

  const wipeAccount = useCallback(async () => {
    await api.wipeAccountData()
    setAuthToken(null)
    setUser(null)
  }, [])

  return {
    user,
    loading,
    modalOpen,
    modalTab,
    oauthError,
    openLogin,
    closeModal,
    loginWithEmail,
    loginWithArchive,
    toggleStrictPrivacy,
    logout,
    wipeAccount,
  }
}
