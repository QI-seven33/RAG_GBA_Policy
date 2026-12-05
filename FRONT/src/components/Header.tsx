import { useEffect, useRef } from 'react'
import { useUi } from '../lib/uiLanguage'
import '../styles/home.css'

/** 顶栏：滚动方向上隐下现，进入影像段落时切换为浅色语气。 */
export function Header({ onOpenChat }: { onOpenChat: () => void }) {
  const { tr } = useUi()
  const head = useRef<HTMLElement>(null)

  useEffect(() => {
    const el = head.current!
    let last = window.scrollY
    let queued = false

    const read = () => {
      queued = false
      const y = window.scrollY
      el.dataset.scrolled = String(y > 48)
      const delta = y - last
      if (Math.abs(delta) > 8) {
        el.dataset.hidden = String(delta > 0 && y > 320)
        last = y
      }
    }

    const onScroll = () => {
      if (queued) return
      queued = true
      requestAnimationFrame(read)
    }

    window.addEventListener('scroll', onScroll, { passive: true })
    read()
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  // 影像段落与深色区块经过顶栏时切换为浅色语气
  useEffect(() => {
    const el = head.current!
    const zones = document.querySelectorAll('#cities, #ask, .site-foot')
    if (!zones.length) return
    const active = new Set<Element>()
    const observer = new IntersectionObserver(
      entries => {
        entries.forEach(entry => {
          if (entry.isIntersecting) active.add(entry.target)
          else active.delete(entry.target)
        })
        el.dataset.tone = active.size ? 'dark' : 'light'
      },
      { rootMargin: '-72px 0px -86% 0px', threshold: 0 },
    )
    zones.forEach(zone => observer.observe(zone))
    return () => observer.disconnect()
  }, [])

  return (
    <header className="site-head" ref={head} data-tone="light">
      <a className="brand" href="#home" aria-label="Explore 首页">
        <span className="brand-mark">Explore</span>
        <span className="brand-dot" aria-hidden="true" />
        <span className="brand-meta">Greater Bay Area</span>
      </a>
      <nav className="nav" aria-label="首页导航">
        <a href="#cities">{tr('城市', '城市', 'Cities')}</a>
        <a href="#index">{tr('十一城', '十一城', 'Eleven cities')}</a>
        <a href="#shape">{tr('就业事项', '就業事項', 'Employment')}</a>
        <a href="#/chat">{tr('就业问答', '就業問答', 'Policy chat')}</a>
        <button className="pill pill-solid head-cta" onClick={onOpenChat} type="button">
          <span className="pill-icon" aria-hidden="true">↗</span>
          {tr('开始对话', '開始對話', 'Start a chat')}
        </button>
      </nav>
    </header>
  )
}
