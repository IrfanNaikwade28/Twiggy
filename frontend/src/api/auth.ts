/** Auth + profile endpoints (backend/app/api/auth.py, profile.py). */

import { apiFetch, setToken, clearToken } from './client'
import type { ProfileResponse, ProfileUpdate, TokenResponse } from '../types'

export interface SignupInput {
  email: string
  password: string
  diet: ProfileResponse['diet']
  city: string
  allergens: string[]
  budget?: number | null
  address?: string | null
}

export async function signup(input: SignupInput): Promise<void> {
  const res = await apiFetch<TokenResponse>('/api/auth/signup', {
    method: 'POST',
    body: input,
    auth: false,
  })
  setToken(res.token)
}

export async function login(email: string, password: string): Promise<void> {
  const res = await apiFetch<TokenResponse>('/api/auth/login', {
    method: 'POST',
    body: { email, password },
    auth: false,
  })
  setToken(res.token)
}

export async function logout(): Promise<void> {
  try {
    await apiFetch<{ message: string }>('/api/auth/logout', { method: 'POST' })
  } finally {
    clearToken()
  }
}

export function getProfile(): Promise<ProfileResponse> {
  return apiFetch<ProfileResponse>('/api/profile')
}

export function updateProfile(patch: ProfileUpdate): Promise<ProfileResponse> {
  return apiFetch<ProfileResponse>('/api/profile', { method: 'PATCH', body: patch })
}
