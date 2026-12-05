const rawBase = (import.meta.env.VITE_API_BASE as string | undefined) ?? ''

export const API_BASE = rawBase.replace(/\/+$/, '')

export async function apiFetch(path: string, init?: RequestInit) {
  const response = await fetch(`${API_BASE}${path}`, { ...init, credentials: 'include' })
  if (response.status === 401 && /^\/api\/(chat|attachments)(\/|$)/.test(path)) {
    window.dispatchEvent(new Event('explore-session-expired'))
  }
  return response
}
