import { useEffect, useId, useRef, useState } from 'react'
import { LOCALES, type Account, type Locale } from '../lib/accounts'
import { useUi } from '../lib/uiLanguage'

export function AccountAvatar({ account, size = 'small' }: {
  account: Pick<Account, 'avatar' | 'name'>
  size?: 'small' | 'large'
}) {
  return (
    <span className={`account-avatar account-avatar--${size}`} aria-hidden="true">
      {account.avatar ? <img src={account.avatar} alt="" /> : Array.from(account.name)[0]?.toUpperCase() || 'E'}
    </span>
  )
}

const languages = Object.entries(LOCALES) as [Locale, string][]

export function LocaleSelect({ value, onChange, label, disabled }: {
  value: Locale; onChange: (value: Locale) => void; label: string; disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  const selected = languages.findIndex(([id]) => id === value)
  const [active, setActive] = useState(selected)
  const button = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const root = useRef<HTMLDivElement>(null)
  const listId = useId()

  useEffect(() => {
    if (!open) return
    list.current?.focus()
    const outside = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])

  function show() {
    setActive(selected)
    setOpen(true)
  }

  function close() {
    setOpen(false)
    button.current?.focus()
  }

  function select(index: number) {
    onChange(languages[index][0])
    close()
  }

  return (
    <div ref={root} className="account-select" data-open={open}
      onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false) }}>
      <button ref={button} type="button" className="account-select-trigger" disabled={disabled} aria-haspopup="listbox"
        aria-expanded={open} aria-controls={listId} aria-label={`${label} · ${LOCALES[value]}`}
        onClick={() => { if (open) close(); else show() }} onKeyDown={event => {
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') { event.preventDefault(); show() }
        }}>
        {LOCALES[value]}
        <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="m4 6 4 4 4-4" /></svg>
      </button>
      <div ref={list} className="account-select-list" id={listId} role="listbox" aria-label={label} aria-hidden={!open}
        tabIndex={-1} aria-activedescendant={open ? `${listId}-${active}` : undefined} onKeyDown={event => {
          const { key } = event
          if (!['ArrowDown', 'ArrowUp', 'Home', 'End', 'Escape', 'Enter', ' '].includes(key)) return
          event.preventDefault()
          if (key === 'Escape') { event.stopPropagation(); close() }
          else if (key === 'Enter' || key === ' ') select(active)
          else if (key === 'Home' || key === 'End') setActive(key === 'Home' ? 0 : languages.length - 1)
          else setActive(index => (index + (key === 'ArrowDown' ? 1 : -1) + languages.length) % languages.length)
        }}>
        {languages.map(([id, name], index) => <div key={id} id={`${listId}-${index}`} role="option" aria-selected={value === id}
          data-active={index === active} onMouseEnter={() => setActive(index)} onMouseDown={event => event.preventDefault()} onClick={() => select(index)}>
          {name}
          {value === id && <svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="m3.5 8 3 3 6-6" /></svg>}
        </div>)}
      </div>
    </div>
  )
}

export function AvatarControl({ account, disabled, onChange, showPreview = true }: {
  account: Account; disabled: boolean; onChange: (file: File | null) => void; showPreview?: boolean
}) {
  const { tr } = useUi()
  const input = useRef<HTMLInputElement>(null)
  return (
    <div className="account-avatar-control">
      {showPreview && <AccountAvatar account={account} size="large" />}
      <input ref={input} hidden type="file" accept="image/jpeg,image/png,image/webp" onChange={event => {
        const file = event.target.files?.[0]
        event.target.value = ''
        if (file) onChange(file)
      }} />
      <button className="account-secondary" type="button" disabled={disabled} onClick={() => input.current?.click()}>
        {tr('更换头像', '更換頭像', 'Change avatar')}
      </button>
      {account.avatar && <button className="account-text" type="button" disabled={disabled} onClick={() => onChange(null)}>
        {tr('移除', '移除', 'Remove')}
      </button>}
    </div>
  )
}
