import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'
import * as authApi from '../api/auth'
import { getToken, UNAUTHORIZED_EVENT } from '../api/client'
import type { ProfileResponse, ProfileUpdate } from '../types'

type AuthStatus = 'loading' | 'anon' | 'authed'

interface AuthContextValue {
  status: AuthStatus
  profile: ProfileResponse | null
  signIn: (email: string, password: string) => Promise<void>
  signUp: (input: authApi.SignupInput) => Promise<void>
  signOut: () => Promise<void>
  refreshProfile: () => Promise<void>
  saveProfile: (patch: ProfileUpdate) => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>(getToken() ? 'loading' : 'anon')
  const [profile, setProfile] = useState<ProfileResponse | null>(null)

  // Restore the session on first load.
  useEffect(() => {
    if (!getToken()) return
    let cancelled = false
    authApi
      .getProfile()
      .then((p) => {
        if (!cancelled) {
          setProfile(p)
          setStatus('authed')
        }
      })
      .catch(() => {
        if (!cancelled) {
          setProfile(null)
          setStatus('anon')
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  // Any 401 from the API drops us back to the auth screen immediately.
  useEffect(() => {
    const onUnauthorized = () => {
      setProfile(null)
      setStatus('anon')
    }
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
  }, [])

  const signIn = useCallback(async (email: string, password: string) => {
    await authApi.login(email, password)
    const p = await authApi.getProfile()
    setProfile(p)
    setStatus('authed')
  }, [])

  const signUp = useCallback(async (input: authApi.SignupInput) => {
    await authApi.signup(input)
    const p = await authApi.getProfile()
    setProfile(p)
    setStatus('authed')
  }, [])

  const signOut = useCallback(async () => {
    try {
      await authApi.logout()
    } finally {
      setProfile(null)
      setStatus('anon')
    }
  }, [])

  const refreshProfile = useCallback(async () => {
    const p = await authApi.getProfile()
    setProfile(p)
  }, [])

  const saveProfile = useCallback(async (patch: ProfileUpdate) => {
    const p = await authApi.updateProfile(patch)
    setProfile(p)
  }, [])

  const value = useMemo<AuthContextValue>(
    () => ({ status, profile, signIn, signUp, signOut, refreshProfile, saveProfile }),
    [status, profile, signIn, signUp, signOut, refreshProfile, saveProfile],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within AuthProvider')
  return ctx
}
