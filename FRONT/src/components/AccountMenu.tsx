import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import type { Account } from '../lib/accounts'
import { useUi } from '../lib/uiLanguage'
import { AccountAvatar } from './AccountFields'

const paths = {
  profile: 'M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2 M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',
  login: 'M14 4h4a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-4 M4 12h11m-4-4 4 4-4 4',
  register: 'M12 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M11 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z M15 11h7m-3.5-3.5v7',
  logout: 'M10 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4 M9 12h11m-4-4 4 4-4 4',
}

function MenuIcon({ name }: { name: keyof typeof paths }) {
  return <svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" strokeWidth="1.65"
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]} /></svg>
}

export function AccountMenu({ account, onNavigate, onLogout, moreIcon, settingsIcon }: {
  account: Account | null; onNavigate: () => void; onLogout: () => Promise<void>; moreIcon: ReactNode; settingsIcon: ReactNode
}) {
  const { tr } = useUi()
  const [open, setOpen] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const listId = useId()

  useEffect(() => {
    if (!open) return
    const closeOutside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', closeOutside)
    return () => document.removeEventListener('pointerdown', closeOutside)
  }, [open])

  function followLink() {
    setOpen(false)
    onNavigate()
  }

  async function signOut() {
    setLeaving(true)
    try { await onLogout() } finally { setLeaving(false); followLink() }
  }

  return (
    <div className="chat-account" ref={root} data-open={open}
      onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false) }}
      onKeyDown={event => {
        if (open && event.key === 'Escape') { event.stopPropagation(); setOpen(false); trigger.current?.focus() }
      }}>
      <button className="chat-account-trigger" type="button" ref={trigger} aria-expanded={open} aria-controls={listId}
        aria-label={tr('账号菜单', '帳戶選單', 'Account menu')} onClick={() => setOpen(value => !value)}>
        {account ? <AccountAvatar account={account} /> : <span className="account-avatar"><MenuIcon name="profile" /></span>}
        <span className="chat-account-name">{account?.name ?? tr('账号', '帳戶', 'Account')}</span>
        {moreIcon}
      </button>
      <div id={listId} className="chat-account-popover" aria-hidden={!open}>
        {account ? <>
          <a tabIndex={open ? 0 : -1} href="#/settings" onClick={followLink}>{settingsIcon}{tr('设置', '設定', 'Settings')}</a>
          <button tabIndex={open ? 0 : -1} type="button" disabled={leaving} onClick={() => void signOut()}><MenuIcon name="logout" />{tr('退出登录', '登出', 'Sign out')}</button>
        </> : <>
          <a tabIndex={open ? 0 : -1} href="#/login" onClick={followLink}><MenuIcon name="login" />{tr('登录', '登入', 'Sign in')}</a>
          <a tabIndex={open ? 0 : -1} href="#/login?mode=register" onClick={followLink}><MenuIcon name="register" />{tr('创建账号', '建立帳戶', 'Create an account')}</a>
        </>}
      </div>
    </div>
  )
}
