import { useEffect } from 'react'
import { ChatPage } from './pages/ChatPage'
import { HomePage } from './pages/HomePage'
import { PlaceholderPage } from './pages/PlaceholderPage'
import { useRoute } from './lib/router'

/**
 * 站点外壳。
 *
 * 首页仍是那套滚动叙事，问答从首页的弹层改成了独立栏目：对话要承载历史、
 * 版本和个人数据，弹层装不下，后面还要加政策库和个人页。
 */
export default function App() {
  const route = useRoute()

  useEffect(() => {
    window.scrollTo(0, 0)
    const titles: Record<string, string> = {
      '/': 'Explore — 一湾，十一城',
      '/chat': '青年就业政策问答 — Explore',
      '/policies': '政策库 — Explore',
      '/me': '我的 — Explore',
    }
    document.title = titles[route.path] ?? titles['/']
  }, [route.path])

  if (route.path === '/chat') return <ChatPage />

  if (route.path === '/policies') {
    return (
      <PlaceholderPage
        kicker="Library · 政策库"
        title={'政策原文，按城市与发文机关排开'}
        lead="问答回答的每一条依据，将来都能在这里顺着城市、发文机关和有效期找回去，而不只是一张检索结果列表。"
        items={[
          '按十一城浏览已入库政策，标出发文字号与现行状态',
          '按就业阶段、申请主体、补贴事项筛选条款',
          '从回答里的依据直接跳到对应条款原文',
        ]}
      />
    )
  }

  if (route.path === '/me') {
    return (
      <PlaceholderPage
        kicker="Profile · 我的"
        title={'你的提问、收藏与常看的政策'}
        lead="这一页要等账号体系落地：登录后同步收藏的政策条款、保存的问答和检索偏好。目前会话已经按浏览器保存在后端，换设备还接不上。"
        items={[
          '登录后跨设备同步会话与收藏',
          '收藏具体条款，而不只是整份文件',
          '按城市与身份维护自己的政策清单',
        ]}
      />
    )
  }

  return <HomePage />
}
