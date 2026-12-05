/**
 * 极简 hash 路由。
 *
 * 首页仍在用 #cities / #index 这类锚点，所以只有以 `#/` 开头的地址才当作路由；
 * 其它 hash 一律视为首页内的锚点，交给平滑滚动处理。
 */

import { useSyncExternalStore } from 'react'

export type Route = {
  path: '/' | '/chat' | '/policies' | '/me' | '/login' | '/settings'
  query: URLSearchParams
  /** 原始 hash，用于缓存快照 */
  hash: string
}

const PATHS = new Set(['/', '/chat', '/policies', '/me', '/login', '/settings'])
const listeners = new Set<() => void>()
let cache: Route | null = null

function parse(): Route {
  const hash = location.hash
  const raw = hash.replace(/^#/, '')

  if (!raw.startsWith('/')) {
    return { path: '/', query: new URLSearchParams(), hash }
  }

  const cut = raw.indexOf('?')
  const pathPart = (cut === -1 ? raw : raw.slice(0, cut)).replace(/\/+$/, '') || '/'
  const query = new URLSearchParams(cut === -1 ? '' : raw.slice(cut + 1))
  const path = (PATHS.has(pathPart) ? pathPart : '/') as Route['path']
  return { path, query, hash }
}

function snapshot(): Route {
  if (cache && cache.hash === location.hash) return cache
  cache = parse()
  return cache
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function emit() {
  cache = null
  listeners.forEach(listener => listener())
}

if (typeof window !== 'undefined') {
  window.addEventListener('hashchange', emit)
}

export function useRoute(): Route {
  return useSyncExternalStore(subscribe, snapshot, snapshot)
}

/** 生成可直接放进 href 的地址，例如 `/chat` → `#/chat`。 */
export function hrefFor(path: string): string {
  return `#${path.startsWith('/') ? path : `/${path}`}`
}

/**
 * 跳转。replace 用 history.replaceState，不新增历史记录——
 * 消费掉地址里的 ?ask= 时用它，避免用户点后退又触发同一个问题。
 */
export function navigate(path: string, options: { replace?: boolean } = {}) {
  const next = hrefFor(path)
  if (location.hash === next) return

  if (options.replace) {
    history.replaceState(null, '', next)
    emit()
  } else {
    location.hash = next
  }
}

/** 只改 hash 路由的查询参数，不触发整页重渲染之外的副作用。 */
export function replaceQuery(path: string, query: URLSearchParams) {
  const search = query.toString()
  navigate(search ? `${path}?${search}` : path, { replace: true })
}
