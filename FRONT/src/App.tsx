import { useCallback, useEffect, useState } from 'react'
import { ChatPage } from './pages/ChatPage'
import { HomePage } from './pages/HomePage'
import { PlaceholderPage } from './pages/PlaceholderPage'
import { LoginPage } from './pages/LoginPage'
import { SettingsPage } from './pages/SettingsPage'
import { AdminPage } from './pages/AdminPage'
import { AccountError, accountRequest, type Account } from './lib/accounts'
import { LanguageContext, LANGUAGE_KEY, storedLanguage, useUi } from './lib/uiLanguage'
import { navigate, useRoute } from './lib/router'
import './styles/accounts.css'

/**
 * 站点外壳。
 *
 * 首页仍是那套滚动叙事，问答从首页的弹层改成了独立栏目：对话要承载历史、
 * 版本和个人数据，弹层装不下，后面还要加政策库和个人页。
 */
export default function App() {
  const [locale, setLocale] = useState(storedLanguage)
  const isAdmin = window.location.pathname.replace(/\/+$/, '') === '/admin'
  const rememberLocale = useCallback((value: Account) => {
    setLocale(value.locale)
    localStorage.setItem(LANGUAGE_KEY, value.locale)
  }, [])

  useEffect(() => { document.documentElement.lang = locale }, [locale])
  useEffect(() => { if (isAdmin) document.title = 'Explore · Admin' }, [isAdmin])

  return <LanguageContext.Provider value={locale}>
    {isAdmin ? <AdminPage /> : <PublicApp onAccount={rememberLocale} />}
  </LanguageContext.Provider>
}

function PublicApp({ onAccount }: { onAccount: (value: Account) => void }) {
  const route = useRoute()
  const { tr } = useUi()
  const [account, setAccount] = useState<Account | null>(null)
  const [draft, setDraft] = useState('')
  const [chatVisited, setChatVisited] = useState(false)
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [retry, setRetry] = useState(0)
  const showChat = route.path === '/chat'
  const showLogin = route.path === '/login'
  const showSettings = route.path === '/settings' || route.path === '/me'
  const inAccountArea = showChat || showLogin || showSettings
  const register = route.query.get('mode') === 'register'
  const requestedSection = route.query.get('section')
  const settingsSection = requestedSection === 'deepseek' || requestedSection === 'preferences' ? requestedSection : 'profile'
  const settingsPath = settingsSection === 'profile' ? '/settings' : `/settings?section=${settingsSection}`
  const settingsLoginPath = settingsSection === 'profile' ? '/login?next=settings' : `/login?next=settings&section=${settingsSection}`
  const afterLogin = route.query.get('next') === 'settings' ? settingsPath : '/chat'

  useEffect(() => {
    let disposed = false
    accountRequest<Account>('/api/accounts/me').then(value => {
      if (disposed) return
      setAccount(value)
      onAccount(value)
      setState('ready')
    }).catch(error => {
      if (disposed) return
      setState(error instanceof AccountError && error.status === 401 ? 'ready' : 'error')
    })
    const expire = () => { setAccount(null); setDraft(''); setState('ready') }
    window.addEventListener('explore-session-expired', expire)
    return () => {
      disposed = true
      window.removeEventListener('explore-session-expired', expire)
    }
  }, [onAccount, retry])

  useEffect(() => {
    window.scrollTo(0, 0)
  }, [route.path])

  useEffect(() => {
    const titles: Record<string, string> = {
      '/': 'Explore — 一湾，十一城',
      '/chat': `${tr('青年就业政策问答', '青年就業政策問答', 'Youth employment policy chat')} — Explore`,
      '/policies': '政策库 — Explore',
      '/me': `${tr('设置', '設定', 'Settings')} — Explore`,
      '/settings': `${tr('设置', '設定', 'Settings')} — Explore`,
      '/login': `${register ? tr('注册', '註冊', 'Register') : tr('登录', '登入', 'Sign in')} — Explore`,
    }
    document.title = titles[route.path] ?? titles['/']
  }, [route.path, tr, register])

  useEffect(() => {
    if (showChat) {
      setChatVisited(true)
      document.body.dataset.page = 'chat'
      return () => { delete document.body.dataset.page }
    }
    if (!inAccountArea) {
      setChatVisited(false)
      setDraft('')
    }
  }, [showChat, inAccountArea])

  useEffect(() => {
    if (showChat) {
      // 旧的弹窗链接仍可跳到对应页面。
      const auth = route.query.get('auth')
      const settings = route.query.get('settings')
      if (auth === 'login' || auth === 'register') {
        navigate(auth === 'register' ? '/login?mode=register' : '/login', { replace: true })
      } else if (settings) {
        const section = settings === 'general' ? 'preferences' : settings
        navigate(section === 'deepseek' || section === 'preferences' ? `/settings?section=${section}` : '/settings', { replace: true })
      }
    } else if (route.path === '/me') {
      navigate(settingsPath, { replace: true })
    } else if (state === 'ready') {
      if (showLogin && account) navigate(afterLogin, { replace: true })
      if (showSettings && !account) {
        navigate(settingsLoginPath, { replace: true })
      }
    }
  }, [account, afterLogin, route, settingsLoginPath, settingsPath, showChat, showLogin, showSettings, state])

  function updateAccount(value: Account) {
    setAccount(value)
    onAccount(value)
  }

  async function signOut() {
    await accountRequest('/api/accounts/logout', 'POST')
    setAccount(null)
    setDraft('')
    navigate('/chat', { replace: true })
  }

  if (inAccountArea) {
    return <>
      {(showChat || chatVisited) && <div hidden={!showChat}>
        <ChatPage key={account?.id ?? 'guest'} account={account} draft={draft} setDraft={setDraft} onLogout={signOut} />
      </div>}
      {!showChat && state !== 'ready' && <main className="account-auth account-shell" aria-busy={state === 'loading'}>
        {state === 'loading'
          ? <p role="status">{tr('正在加载…', '正在載入…', 'Loading…')}</p>
          : <div className="account-form">
            <p role="alert">{tr('无法连接账号服务。', '無法連線至帳戶服務。', 'Could not reach the account service.')}</p>
            <button className="account-primary" onClick={() => { setState('loading'); setRetry(value => value + 1) }}>{tr('重试', '重試', 'Retry')}</button>
            <a className="account-text" href="#/chat">{tr('返回问答', '返回問答', 'Back to chat')}</a>
          </div>}
      </main>}
      {state === 'ready' && <>
        {showLogin && !account && <LoginPage key={register ? 'register' : 'login'} initialMode={register ? 'register' : 'login'} onSession={value => {
          updateAccount(value)
          navigate(afterLogin, { replace: true })
        }} />}
        {showSettings && account && <SettingsPage key={account.id} account={account} section={settingsSection} onChange={updateAccount} />}
      </>}
    </>
  }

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

  return <HomePage />
}
