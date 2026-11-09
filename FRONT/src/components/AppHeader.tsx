import { hrefFor, useRoute } from '../lib/router'

const LINKS = [
  { path: '/', label: '首页' },
  { path: '/chat', label: '政策问答' },
  { path: '/policies', label: '政策库' },
  { path: '/me', label: '我的' },
] as const

/** 内页顶栏：回到首页 / 问答 / 政策库 / 我的。首页有自己的滚动隐现顶栏，不用这个。 */
export function AppHeader() {
  const route = useRoute()

  return (
    <header className="appnav">
      <a className="appnav-brand" href={hrefFor('/')} aria-label="Explore 首页">
        <span className="appnav-mark">Explore</span>
        <span className="appnav-dot" aria-hidden="true" />
        <span className="appnav-meta">Greater Bay Area</span>
      </a>

      <nav className="appnav-links" aria-label="站内导航">
        {LINKS.map(link => (
          <a
            key={link.path}
            href={hrefFor(link.path)}
            data-active={route.path === link.path}
            aria-current={route.path === link.path ? 'page' : undefined}
          >
            {link.label}
          </a>
        ))}
      </nav>

      <p className="appnav-note">
        <span className="appnav-live" aria-hidden="true" />
        RAG · 政策知识库
      </p>
    </header>
  )
}
