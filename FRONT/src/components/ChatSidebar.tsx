import { useEffect, useRef, useState } from 'react'
import { listTime } from '../lib/format'
import type { ThreadSummary } from '../lib/chat'
import type { LoadState } from './ChatThread'

/**
 * 历史会话。
 *
 * 后端把「置顶优先、最近活跃」排好序返回，这里只按 pinned 分组。
 * 重命名、置顶、删除都直接打接口，成功后由父组件更新列表。
 */
export function ChatSidebar({
  threads,
  state,
  error,
  activeId,
  keyword,
  open,
  onKeyword,
  onSelect,
  onNew,
  onReload,
  onPin,
  onRename,
  onDelete,
  onClose,
}: {
  threads: ThreadSummary[]
  state: LoadState
  error: string | null
  activeId: string | null
  keyword: string
  open: boolean
  onKeyword: (value: string) => void
  onSelect: (thread: ThreadSummary) => void
  onNew: () => void
  onReload: () => void
  onPin: (thread: ThreadSummary, pinned: boolean) => void
  onRename: (thread: ThreadSummary, title: string) => void
  onDelete: (thread: ThreadSummary) => void
  onClose: () => void
}) {
  const [menuFor, setMenuFor] = useState<string | null>(null)
  const [renameFor, setRenameFor] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const [confirmFor, setConfirmFor] = useState<string | null>(null)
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
              aria-label="会话标题"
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
            <span className="ws-item-title">{thread.title || '未命名会话'}</span>
            <span className="ws-item-meta">
              <span className="num">{listTime(thread.updated_at)}</span>
              {thread.pinned && <span className="ws-item-pin">置顶</span>}
            </span>
          </button>
        )}

        {!editing && (
          <button
            className="ws-item-more"
            type="button"
            aria-label="会话操作"
            aria-expanded={menuFor === thread.thread_id}
            onClick={() => {
              setMenuFor(current => (current === thread.thread_id ? null : thread.thread_id))
              setConfirmFor(null)
            }}
          >
            ⋯
          </button>
        )}

        {menuFor === thread.thread_id && !editing && (
          <div className="ws-item-menu" role="menu">
            {confirming ? (
              <>
                <p className="ws-menu-note">删除后无法恢复，包括其中的版本分支。</p>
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
                  确认删除
                </button>
                <button
                  className="ws-menu-item"
                  type="button"
                  role="menuitem"
                  onClick={() => setConfirmFor(null)}
                >
                  取消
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
                  {thread.pinned ? '取消置顶' : '置顶会话'}
                </button>
                <button
                  className="ws-menu-item"
                  type="button"
                  role="menuitem"
                  onClick={() => startRename(thread)}
                >
                  重命名
                </button>
                <button
                  className="ws-menu-del"
                  type="button"
                  role="menuitem"
                  onClick={() => setConfirmFor(thread.thread_id)}
                >
                  删除会话
                </button>
              </>
            )}
          </div>
        )}
      </li>
    )
  }

  return (
    <aside className="ws-side" data-open={open} aria-label="历史会话">
      <div className="ws-side-head">
        <div>
          <span className="label">History · 会话</span>
          <p className="ws-side-count num">{threads.length} 段</p>
        </div>
        <div className="ws-side-tools">
          <button className="ws-icon" type="button" onClick={onReload} aria-label="刷新会话列表">
            ↻
          </button>
          <button className="ws-icon" type="button" onClick={onNew} aria-label="新建对话">
            ＋
          </button>
        </div>
      </div>

      <div className="ws-search">
        <span className="ws-search-icon" aria-hidden="true">
          <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.4">
            <circle cx="7" cy="7" r="4.4" />
            <path d="M10.4 10.4 14 14" strokeLinecap="round" />
          </svg>
        </span>
        <input
          className="ws-search-input"
          value={keyword}
          onChange={event => onKeyword(event.target.value)}
          placeholder="搜索会话标题"
          aria-label="搜索会话标题"
          autoComplete="off"
        />
        {keyword && (
          <button
            className="ws-search-clear"
            type="button"
            onClick={() => onKeyword('')}
            aria-label="清除搜索"
          >
            ✕
          </button>
        )}
      </div>

      <div className="ws-list">
        {state === 'loading' && (
          <div className="ws-list-skeleton" aria-label="正在读取会话列表">
            {[0, 1, 2, 3, 4].map(index => (
              <i key={index} />
            ))}
          </div>
        )}

        {state === 'error' && (
          <div className="ws-list-error">
            <p>{error || '会话列表没能读出来'}</p>
            <button className="msg-act" type="button" onClick={onReload}>
              重试
            </button>
          </div>
        )}

        {state === 'ready' && threads.length === 0 && (
          <p className="ws-list-empty">
            {searching ? '没有找到匹配的会话。' : '还没有会话。问第一个问题，这里就会留下记录。'}
          </p>
        )}

        {state === 'ready' && threads.length > 0 && (
          <>
            {pinned.length > 0 && !searching && (
              <>
                <p className="ws-group">置顶</p>
                <ul className="ws-items">{pinned.map(row)}</ul>
              </>
            )}
            <p className="ws-group">{searching ? '搜索结果' : '最近'}</p>
            <ul className="ws-items">{(searching ? threads : recent).map(row)}</ul>
          </>
        )}
      </div>

      <p className="ws-side-foot">会话与版本保存在后端 PostgreSQL</p>
    </aside>
  )
}
