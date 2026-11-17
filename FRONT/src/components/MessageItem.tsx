import { useEffect, useRef, useState } from 'react'
import { AttachmentCards } from './AttachmentCards'
import { AnswerBody } from './AnswerBody'
import { SourceList } from './SourceList'
import { MessageRuntime } from './MessageRuntime'
import { versionIndex, versionsOf, type Msg } from '../lib/messages'
import { stampTime } from '../lib/format'
import type { VersionEntry } from '../lib/chat'

const ACTION_HINT = 'Ctrl / ⌘ + Enter 重发'

/**
 * 一条消息。提问可以就地改写后重发，回答可以重新生成；
 * 同一位置有多个版本时，左右箭头直接切换，切换的是后端 active leaf。
 *
 * 操作栏只在悬停时出现，全部用图标：一行小字按钮会把回答的右侧切碎。
 */
export function MessageItem({
  msg,
  versions,
  busy,
  onRegenerate,
  onEdit,
  onSwitchVersion,
  onCopy,
}: {
  msg: Msg
  versions: Record<string, VersionEntry[]>
  busy: boolean
  onRegenerate: (msg: Msg) => void
  onEdit: (msg: Msg, text: string) => void
  onSwitchVersion: (msg: Msg, branchNum: number) => void
  onCopy: (text: string) => void
}) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [copied, setCopied] = useState(false)
  const area = useRef<HTMLTextAreaElement>(null)
  const copyTimer = useRef<number | undefined>(undefined)

  const list = versionsOf(versions, msg.versionGroupId)
  const index = versionIndex(list, msg.versionNum)
  const showVersions = list.length > 1 && index >= 0
  const settled = msg.phase !== 'streaming'

  useEffect(() => {
    if (!editing) return
    const el = area.current
    if (!el) return
    el.focus()
    el.setSelectionRange(el.value.length, el.value.length)
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`
  }, [editing])

  useEffect(() => {
    return () => {
      if (copyTimer.current) window.clearTimeout(copyTimer.current)
    }
  }, [])

  const startEdit = () => {
    if (busy) return
    setDraft(msg.text)
    setEditing(true)
  }

  const submitEdit = () => {
    const text = draft.trim()
    if ((!text && !msg.attachments?.length) || busy) return
    setEditing(false)
    onEdit(msg, text)
  }

  const copy = () => {
    onCopy(msg.text)
    setCopied(true)
    if (copyTimer.current) window.clearTimeout(copyTimer.current)
    copyTimer.current = window.setTimeout(() => setCopied(false), 1400)
  }

  const versionControls = showVersions && (
    <span className="ver" aria-label={`版本 ${index + 1} / ${list.length}`}>
      <button
        className="ver-step"
        type="button"
        onClick={() => onSwitchVersion(msg, list[index - 1].branch_num)}
        disabled={busy || index === 0}
        aria-label="上一版"
        title="上一版"
      >
        <IconChevron dir="left" />
      </button>
      <span className="ver-num">
        {index + 1} / {list.length}
      </span>
      <button
        className="ver-step"
        type="button"
        onClick={() => onSwitchVersion(msg, list[index + 1].branch_num)}
        disabled={busy || index === list.length - 1}
        aria-label="下一版"
        title="下一版"
      >
        <IconChevron dir="right" />
      </button>
    </span>
  )

  return (
    <article
      id={`msg-${msg.key}`}
      className="msg-wrap"
      data-role={msg.role}
      data-phase={msg.phase}
      data-has-version={showVersions}
    >
      {msg.role === 'user' ? (
        editing ? (
          <div className="msg-edit">
            <AttachmentCards files={msg.attachments}/>
            <textarea
              className="msg-edit-input"
              ref={area}
              value={draft}
              rows={2}
              maxLength={4000}
              aria-label="修改这条提问"
              onChange={event => {
                setDraft(event.target.value)
                const el = event.currentTarget
                el.style.height = 'auto'
                el.style.height = `${Math.min(el.scrollHeight, 220)}px`
              }}
              onKeyDown={event => {
                if (event.key === 'Escape') setEditing(false)
                if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
                  event.preventDefault()
                  submitEdit()
                }
              }}
            />
            <div className="msg-edit-foot">
              <span className="msg-edit-hint">{ACTION_HINT}</span>
              <div className="msg-edit-actions">
                <button className="msg-textbtn" type="button" onClick={() => setEditing(false)}>
                  取消
                </button>
                <button
                  className="upill"
                  type="button"
                  onClick={submitEdit}
                  disabled={(!draft.trim() && !msg.attachments?.length) || busy}
                >
                  保存并重发
                </button>
              </div>
            </div>
          </div>
        ) : (
          <div className="msg-user-content">
            <AttachmentCards files={msg.attachments}/>
            {msg.text && <p className="msg" data-role="user">{msg.text}</p>}
          </div>
        )
      ) : (
        <div className="msg msg-answer">
          {msg.runtime && <MessageRuntime runtime={msg.runtime} />}
          {msg.text ? (
            <AnswerBody text={msg.text} streaming={msg.phase === 'streaming'} />
          ) : (
            msg.phase === 'streaming' && !msg.runtime && (
              <span className="typing" aria-label="正在作答">
                <i />
                <i />
                <i />
              </span>
            )
          )}

          {msg.phase === 'error' && <p className="msg-error">{msg.error}</p>}

          {settled && msg.phase !== 'stopped' && msg.sourcesVisible !== false && <SourceList sources={msg.sources} evidence={msg.evidence} />}
        </div>
      )}

      {!editing && (msg.role === 'user' || msg.text || showVersions) && (
        <div className="msg-actions">
          {msg.role === 'assistant' && versionControls}
          {/* 时间戳放最前，按钮淡入时它不会跟着挪位 */}
          {settled && msg.createdAt && (
            <time className="msg-time" dateTime={new Date(msg.createdAt).toISOString()}>
              {stampTime(msg.createdAt)}
            </time>
          )}

          {msg.text && (
            <button
              className="msg-act"
              type="button"
              onClick={copy}
              aria-label={copied ? '已复制' : '复制'}
              title={copied ? '已复制' : '复制'}
              data-done={copied}
            >
              {copied ? <IconCheck /> : <IconCopy />}
            </button>
          )}

          {msg.role === 'user' && msg.messageId && settled && (
            <button
              className="msg-act"
              type="button"
              onClick={startEdit}
              disabled={busy}
              aria-label="编辑"
              title="编辑后重发"
            >
              <IconPen />
            </button>
          )}

          {msg.role === 'assistant' && msg.messageId && settled && (
            <button
              className="msg-act"
              type="button"
              onClick={() => onRegenerate(msg)}
              disabled={busy}
              aria-label="重新生成"
              title="重新生成"
            >
              <IconRetry />
            </button>
          )}

          {/* 编辑会在提问上开分支，重新生成会在回答上开分支：两边都要能切版本 */}
          {msg.role === 'user' && versionControls}
        </div>
      )}
    </article>
  )
}

const ICON = {
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.7,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
} as const

function IconCopy() {
  return (
    <svg viewBox="0 0 24 24" width="15" height="15" {...ICON} aria-hidden="true">
      <rect x="9" y="9" width="11" height="11" rx="2.6" />
      <path d="M15 6.5V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h.5" />
    </svg>
  )
}

function IconCheck() {
  return (
    <svg viewBox="0 0 24 24" width="15" height="15" {...ICON} aria-hidden="true">
      <path d="m5 12.5 4.6 4.5L19 6.8" />
    </svg>
  )
}

function IconPen() {
  return (
    <svg viewBox="0 0 24 24" width="15" height="15" {...ICON} aria-hidden="true">
      <path d="M4 20h4l10.5-10.5a2.1 2.1 0 0 0-3-3L5 17v3Z" />
      <path d="m14.5 5.5 3 3" />
    </svg>
  )
}

function IconRetry() {
  return (
    <svg viewBox="0 0 24 24" width="15" height="15" {...ICON} aria-hidden="true">
      <path d="M20 11a8 8 0 1 0-2.6 6" />
      <path d="M20 4.5V11h-6.2" />
    </svg>
  )
}

function IconChevron({ dir }: { dir: 'left' | 'right' }) {
  return (
    <svg viewBox="0 0 24 24" width="14" height="14" {...ICON} aria-hidden="true">
      <path d={dir === 'left' ? 'm14.5 5.5-6.5 6.5 6.5 6.5' : 'm9.5 5.5 6.5 6.5-6.5 6.5'} />
    </svg>
  )
}
