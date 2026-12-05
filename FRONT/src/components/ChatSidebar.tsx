import { useEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { createPortal } from 'react-dom'
import type { ThreadSummary } from '../lib/chat'
import type { LoadState } from './ChatThread'
import { hrefFor } from '../lib/router'
import type { Account } from '../lib/accounts'
import { useUi } from '../lib/uiLanguage'
import { AccountMenu } from './AccountMenu'

/**
 * 历史会话。
 *
 * 后端把「置顶优先、最近活跃」排好序返回，这里只按 pinned 分组。
 * 重命名、置顶、删除都直接打接口，成功后由父组件更新列表。
 *
 * 顶部只放两个图标：收起面板、搜索。搜索不再常驻一个输入框占地，
 * 点开是一个居中的浮层——它是一次性的动作，不该长期占据列表上方的一整行。
 */
export function ChatSidebar({
  account,
  threads,
  state,
  error,
  activeId,
  keyword,
  open,
  sideOpen,
  onKeyword,
  onSelect,
  onNew,
  onReload,
  onPin,
  onRename,
  onDelete,
  onClose,
  onLogout,
  onToggleSide,
}: {
  account: Account | null
  threads: ThreadSummary[]
  state: LoadState
  error: string | null
  activeId: string | null
  keyword: string
  open: boolean
  sideOpen: boolean
  onKeyword: (value: string) => void
  onSelect: (thread: ThreadSummary) => void
  onNew: () => void
  onReload: () => void
  onPin: (thread: ThreadSummary, pinned: boolean) => void
  onRename: (thread: ThreadSummary, title: string) => void
  onDelete: (thread: ThreadSummary) => void
  onClose: () => void
  onLogout: () => Promise<void>
  onToggleSide: () => void
}) {
  const { tr } = useUi()
  const [menuFor, setMenuFor] = useState<string | null>(null)
  const [renameFor, setRenameFor] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [confirmFor, setConfirmFor] = useState<string | null>(null)
  const [searchOpen, setSearchOpen] = useState(false)
  const renameInput = useRef<HTMLInputElement>(null)
  /** 回车提交或 Esc 取消后，输入框卸载会再触发一次 blur，用它挡掉重复提交。 */
  const skipBlur = useRef(false)

  useEffect(() => {
    if (!renameFor) return
    const el = renameInput.current
    el?.focus()
    el?.select()
  }, [renameFor])

  useEffect(() => {
    if (!menuFor) return
    const close = (event: MouseEvent) => {
      const target = event.target as HTMLElement | null
      if (target?.closest('[data-thread-menu]')) return
      setMenuFor(null)
      setConfirmFor(null)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [menuFor])

  const startRename = (thread: ThreadSummary) => {
    setMenuFor(null)
    setConfirmFor(null)
    setDraft(thread.title)
    skipBlur.current = false
    setRenameFor(thread.thread_id)
  }

  const submitRename = (thread: ThreadSummary) => {
    const title = draft.trim()
    setRenameFor(null)
    if (!title || title === thread.title) return
    onRename(thread, title)
  }

  const pinned = threads.filter(thread => thread.pinned)
  const recent = threads.filter(thread => !thread.pinned)
  const searching = keyword.trim().length > 0

  const row = (thread: ThreadSummary) => {
    const active = thread.thread_id === activeId
    const editing = renameFor === thread.thread_id
    const confirming = confirmFor === thread.thread_id

    return (
      <li className="ws-item" data-active={active} key={thread.thread_id} data-thread-menu>
        {editing ? (
          <div className="ws-rename">
            <input
              className="ws-rename-input"
              ref={renameInput}
              value={draft}
              maxLength={100}
              aria-label={tr('会话标题', '對話標題', 'Chat title')}
              onChange={event => setDraft(event.target.value)}
              onKeyDown={event => {
                if (event.key === 'Enter') {
                  event.preventDefault()
                  skipBlur.current = true
                  submitRename(thread)
                }
                if (event.key === 'Escape') {
                  skipBlur.current = true
                  setRenameFor(null)
                }
              }}
              onBlur={() => {
                if (skipBlur.current) {
                  skipBlur.current = false
                  return
                }
                submitRename(thread)
              }}
            />
          </div>
        ) : (
          <button
            className="ws-item-main"
            type="button"
            onClick={() => {
              onSelect(thread)
              onClose()
            }}
            aria-current={active ? 'true' : undefined}
          >
            <ThreadTitle text={thread.title || tr('未命名会话', '未命名對話', 'Untitled chat')} />
          </button>
        )}

        {!editing && (
          <button
            className="ws-item-more"
            type="button"
            aria-label={tr('会话操作', '對話操作', 'Chat actions')}
            aria-expanded={menuFor === thread.thread_id}
            onClick={() => {
              setMenuFor(current => (current === thread.thread_id ? null : thread.thread_id))
              setConfirmFor(null)
            }}
          >
            <IconMore />
          </button>
        )}

        {menuFor === thread.thread_id && !editing && (
          <div className="ws-item-menu" role="menu">
            {confirming ? (
              <>
                <p className="ws-menu-note">{tr('删除后无法恢复，包括其中的版本分支。', '刪除後無法復原，包括其中的版本分支。', 'Deleting this chat also deletes its versions.')}</p>
                <button
                  className="ws-menu-del"
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMenuFor(null)
                    setConfirmFor(null)
                    onDelete(thread)
                  }}
                >
                  {tr('确认删除', '確認刪除', 'Delete permanently')}
                </button>
                <button
                  className="ws-menu-item"
                  type="button"
                  role="menuitem"
                  onClick={() => setConfirmFor(null)}
                >
                  {tr('取消', '取消', 'Cancel')}
                </button>
              </>
            ) : (
              <>
                <button
                  className="ws-menu-item"
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMenuFor(null)
                    onPin(thread, !thread.pinned)
                  }}
                >
                  {thread.pinned ? tr('取消置顶', '取消置頂', 'Unpin chat') : tr('置顶会话', '置頂對話', 'Pin chat')}
                </button>
                <button
                  className="ws-menu-item"
                  type="button"
                  role="menuitem"
                  onClick={() => startRename(thread)}
                >
                  {tr('重命名', '重新命名', 'Rename')}
                </button>
                <button
                  className="ws-menu-del"
                  type="button"
                  role="menuitem"
                  onClick={() => setConfirmFor(thread.thread_id)}
                >
                  {tr('删除会话', '刪除對話', 'Delete chat')}
                </button>
              </>
            )}
          </div>
        )}
      </li>
    )
  }

  const toggleLabel = sideOpen ? tr('收起会话列表', '收起對話清單', 'Collapse chat list') : tr('展开会话列表', '展開對話清單', 'Expand chat list')
  const searchLabel = tr('搜索会话', '搜尋對話', 'Search chats')
  return (
    <aside className="ws-side" data-open={open} aria-label={tr('历史会话', '對話記錄', 'Chat history')}>
      <div className="ws-side-head">
        <button
          className="ws-icon"
          type="button"
          aria-label={toggleLabel}
          aria-expanded={sideOpen}
          title={toggleLabel}
          onClick={onToggleSide}
        >
          <IconPanel />
        </button>

        {account && <button
          className="ws-icon"
          type="button"
          aria-label={searchLabel}
          title={searchLabel}
          onClick={() => setSearchOpen(true)}
        >
          <IconSearch />
        </button>}
      </div>

      <a className="ws-new" href={hrefFor('/')}>
        <IconHome />
        {tr('首页', '首頁', 'Home')}
      </a>

      <button className="ws-new" type="button" onClick={onNew}>
        <IconCompose />
        {tr('新对话', '新對話', 'New chat')}
      </button>

      <div className="ws-list">
        {!account && <p className="ws-list-empty">{tr('登录后查看会话记录', '登入後查看對話記錄', 'Sign in to see your chats')}</p>}
        {account && state === 'loading' && (
          <div className="ws-list-skeleton" aria-label={tr('正在读取会话列表', '正在載入對話清單', 'Loading chats')}>
            {[0, 1, 2, 3, 4].map(index => (
              <i key={index} />
            ))}
          </div>
        )}

        {account && state === 'error' && (
          <div className="ws-list-error">
            <p>{error || '会话列表没能读出来'}</p>
            <button className="msg-act" type="button" onClick={onReload}>
              {tr('重试', '重試', 'Retry')}
            </button>
          </div>
        )}

        {account && state === 'ready' && threads.length === 0 && (
          <p className="ws-list-empty">
            {searching ? tr('没有找到匹配的会话。', '找不到相符的對話。', 'No matching chats.') : tr('还没有会话。问第一个问题，这里就会留下记录。', '還沒有對話。提出第一個問題後，對話會出現在這裏。', 'Your chats will appear here.')}
          </p>
        )}

        {account && state === 'ready' && threads.length > 0 && (
          <>
            {pinned.length > 0 && !searching && (
              <>
                <p className="ws-group">{tr('置顶', '置頂', 'Pinned')}</p>
                <ul className="ws-items">{pinned.map(row)}</ul>
              </>
            )}
            {(!searching || recent.length > 0) && (
              <p className="ws-group">{searching ? tr('搜索结果', '搜尋結果', 'Search results') : tr('最近', '最近', 'Recent')}</p>
            )}
            <ul className="ws-items">{(searching ? threads : recent).map(row)}</ul>
          </>
        )}
      </div>

      <div className="ws-side-foot">
        <AccountMenu account={account} onNavigate={onClose} onLogout={onLogout} moreIcon={<IconMore />} settingsIcon={<IconGear />} />
      </div>

      {searchOpen && (
        <SearchDialog
          threads={threads}
          keyword={keyword}
          onKeyword={onKeyword}
          onSelect={thread => {
            onSelect(thread)
            setSearchOpen(false)
            onKeyword('')
          }}
          onClose={() => {
            setSearchOpen(false)
            onKeyword('')
          }}
        />
      )}
    </aside>
  )
}

/**
 * 搜索浮层。
 *
 * 用 portal 挂到 body 上：侧栏有 overflow: hidden，窄屏还带 transform，
 * 直接放在里面会被裁掉或被定位到侧栏坐标系。
 *
 * 背景只压一层半透明灰，不做模糊——模糊会把底下的正文糊成一片噪点，
 * 搜索需要的是「其余部分退后」，不是「其余部分失焦」。
 */
function SearchDialog({
  threads,
  keyword,
  onKeyword,
  onSelect,
  onClose,
}: {
  threads: ThreadSummary[]
  keyword: string
  onKeyword: (value: string) => void
  onSelect: (thread: ThreadSummary) => void
  onClose: () => void
}) {
  const { tr } = useUi()
  const searchLabel = tr('搜索会话', '搜尋對話', 'Search chats')
  const closeLabel = tr('关闭搜索', '關閉搜尋', 'Close search')
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => {
    input.current?.focus()
  }, [])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])

  const query = keyword.trim().toLowerCase()
  const matched = query
    ? threads.filter(thread => (thread.title || '').toLowerCase().includes(query))
    : threads
  const list = matched.slice(0, 8)

  return createPortal(
    <div className="ws-finder" role="dialog" aria-modal="true" aria-label={searchLabel}>
      <button className="ws-finder-veil" type="button" aria-label={closeLabel} onClick={onClose} />

      <div className="ws-finder-panel">
        <div className="ws-finder-field">
          <span className="ws-finder-icon" aria-hidden="true">
            <IconSearch size={17} />
          </span>
          <input
            ref={input}
            className="ws-finder-input"
            value={keyword}
            onChange={event => onKeyword(event.target.value)}
            placeholder={`${searchLabel}…`}
            aria-label={searchLabel}
            autoComplete="off"
            spellCheck={false}
          />
          <button
            className="ws-finder-close"
            type="button"
            onClick={onClose}
            aria-label={closeLabel}
            title={closeLabel}
          >
            <IconClose size={13} />
          </button>
        </div>

        <ul className="ws-finder-list">
          {list.map(thread => (
            <li key={thread.thread_id}>
              <button
                className="ws-finder-item"
                type="button"
                onClick={() => onSelect(thread)}
              >
                {thread.title || tr('未命名会话', '未命名對話', 'Untitled chat')}
              </button>
            </li>
          ))}
          {list.length === 0 && <li className="ws-finder-empty">{tr('没有找到匹配的会话。', '找不到相符的對話。', 'No matching chats.')}</li>}
        </ul>
      </div>
    </div>,
    document.body,
  )
}

/** 只有超出可见宽度的标题才滚动，短标题保持静止。 */
function ThreadTitle({ text }: { text: string }) {
  const label = useRef<HTMLSpanElement>(null)
  const content = useRef<HTMLSpanElement>(null)
  const [distance, setDistance] = useState(0)
  useEffect(() => {
    const outer = label.current
    const inner = content.current
    if (!outer || !inner) return
    const measure = () => setDistance(Math.max(0, Math.ceil(inner.scrollWidth - outer.clientWidth)))
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(outer)
    observer.observe(inner)
    return () => observer.disconnect()
  }, [text])
  return <span className="ws-item-title" ref={label} data-overflow={distance > 0}
    style={{ '--title-travel': `${-distance}px`, '--title-duration': `${Math.max(4, distance / 26 + 2)}s` } as CSSProperties}>
    <span className="ws-item-title-text" ref={content}>{text}</span>
  </span>
}

const ICON = {
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.7,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
} as const

function IconPanel() {
  return (
    <svg viewBox="0 0 24 24" width="17" height="17" {...ICON} aria-hidden="true">
      <rect x="3.2" y="4.2" width="17.6" height="15.6" rx="4.4" />
      <path d="M9.4 4.2v15.6" />
    </svg>
  )
}

function IconSearch({ size = 15 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} {...ICON} aria-hidden="true">
      <circle cx="10.8" cy="10.8" r="6.3" />
      <path d="m15.6 15.6 4.4 4.4" />
    </svg>
  )
}

function IconHome() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" {...ICON} aria-hidden="true">
      <path d="m3.5 10 8.5-7 8.5 7M5.5 8.5V19a1.5 1.5 0 0 0 1.5 1.5h10a1.5 1.5 0 0 0 1.5-1.5V8.5" />
      <path d="M9.5 20.5v-7h5v7" />
    </svg>
  )
}

/** 方框加一支笔：与「新对话」这件事对应，比单独的加号清楚。 */
function IconCompose() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" {...ICON} aria-hidden="true">
      <path d="M20 12.5V18a2.5 2.5 0 0 1-2.5 2.5H6A2.5 2.5 0 0 1 3.5 18V6.5A2.5 2.5 0 0 1 6 4h5.6" />
      <path d="M17.6 3.4a1.9 1.9 0 0 1 2.7 2.7l-7.5 7.5-3.4.7.7-3.4Z" />
    </svg>
  )
}

function IconMore() {
  return (
    <svg viewBox="0 0 24 24" width="14" height="14" fill="currentColor" aria-hidden="true">
      <circle cx="5.5" cy="12" r="1.4" />
      <circle cx="12" cy="12" r="1.4" />
      <circle cx="18.5" cy="12" r="1.4" />
    </svg>
  )
}

function IconClose({ size = 12 }: { size?: number }) {
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} {...ICON} aria-hidden="true">
      <path d="m6 6 12 12M18 6 6 18" />
    </svg>
  )
}

/** 两条滑杆：这是「设置 / 调节」最干净的画法，不带齿轮的锯齿。 */
function IconGear() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" {...ICON} aria-hidden="true">
      <path d="M4 7.5h7M15.5 7.5H20M4 16.5h4.5M13 16.5h7" />
      <circle cx="13.2" cy="7.5" r="2.3" />
      <circle cx="10.7" cy="16.5" r="2.3" />
    </svg>
  )
}
