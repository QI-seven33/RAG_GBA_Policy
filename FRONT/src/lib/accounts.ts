import { apiFetch } from './http'

export const LOCALES = {
  'zh-CN': '简体中文',
  'zh-HK': '繁體中文',
  en: 'English',
} as const

export type Locale = keyof typeof LOCALES

export type Account = {
  id: string
  workspace_id: string
  name: string
  email: string
  locale: Locale
  avatar: string | null
  has_api_key: boolean
  is_original: boolean
  created_at: string
}

export class AccountError extends Error {
  constructor(public status: number, public code: string) {
    super(code)
  }
}

export async function accountRequest<T>(path: string, method = 'GET', data?: object): Promise<T> {
  const upload = data instanceof FormData
  const response = await apiFetch(path, {
    method,
    headers: data && !upload ? { 'Content-Type': 'application/json' } : undefined,
    body: upload ? data : data ? JSON.stringify(data) : undefined,
  })
  if (response.status === 204) return undefined as T
  const json = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = typeof json?.detail === 'string' ? json.detail : json?.message
    throw new AccountError(response.status, detail ?? 'request_failed')
  }
  return json as T
}

export function uploadAvatar(path: string, file: File) {
  const body = new FormData()
  body.set('file', file)
  return accountRequest<Account>(path, 'PUT', body)
}
