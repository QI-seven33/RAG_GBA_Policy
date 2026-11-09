import { useEffect, useRef, useState } from 'react'
import { AnswerBody } from './AnswerBody'
import { SourceList } from './SourceList'
import { clockTime } from '../lib/format'
import { versionIndex, versionsOf, type Msg } from '../lib/messages'
import type { VersionEntry } from '../lib/chat'

const ACTION_HINT = 'Ctrl / ⌘ + Enter 重发'

/**
 * 一条消息。提问可以就地改写后重发，回答可以重新生成；
 * 同一位置有多个版本时，左右箭头直接切换，切换的是后端 active leaf。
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
  const area = useRef<HTMLTextAreaElement>(null)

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

  const startEdit = () => {
    if (busy) return
    setDraft(msg.text)
    setEditing(true)
  }

  const submitEdit = () => {
    const text = draft.trim()
    if (!text || busy) return
    setEditing(false)
    onEdit(msg, text)
  }

  return (
    <article
      className="msg-wrap"
      data-role={msg.role}
      data-phase={msg.phase}
      data-has-version={showVersions}
    >
      {msg.role === 'user' ? (
        editing ? (
          <div className="msg-edit">
            <textarea
              className="msg-edit-input"
              ref={area}
              value={draft}
              rows={2}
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
                <button className="msg-act" type="button" onClick={() => setEditing(false)}>
                  取消
                </button>
                <button
                  className="upill"
                  type="button"
                  onClick={submitEdit}
                  disabled={!draft.trim() || busy}
                >
                  保存并重发
                </button>
              </div>
            </div>
          </div>
        ) : (
          <p className="msg" data-role="user">
            {msg.text}
          </p>
        )
      ) : (
        <div className="msg msg-answer">
          {msg.text ? (
            <AnswerBody text={msg.text} streaming={msg.phase === 'streaming'} />
          ) : (
            msg.phase === 'streaming' && (
              <span className="typing" aria-label="正在作答">
                <i />
                <i />
                <i />
              </span>
            )
          )}

          {msg.phase === 'stopped' && <p className="msg-state">已停止生成</p>}

          {msg.phase === 'error' && <p className="msg-error">{msg.error}</p>}

          {settled && <SourceList sources={msg.sources} evidence={msg.evidence} />}
        </div>
      )}

      {!editing && (
        <div className="msg-actions">
          {msg.createdAt && <span className="msg-time num">{clockTime(msg.createdAt)}</span>}

          {msg.text && (
            <button className="msg-act" type="button" onClick={() => onCopy(msg.text)}>
              复制
            </button>
          )}

          {msg.role === 'user' && msg.messageId && settled && (
            <button className="msg-act" type="button" onClick={startEdit} disabled={busy}>
              编辑
            </button>
          )}

          {msg.role === 'assistant' && msg.messageId && settled && (
            <button
              className="msg-act"
              type="button"
              onClick={() => onRegenerate(msg)}
              disabled={busy}
            >
              重新生成
            </button>
          )}

          {/* 编辑会在提问上开分支，重新生成会在回答上开分支：两边都要能切版本 */}
          {showVersions && (
            <span className="ver" aria-label={`版本 ${index + 1} / ${list.length}`}>
              <button
                className="ver-step"
                type="button"
                onClick={() => onSwitchVersion(msg, list[index - 1].branch_num)}
                disabled={busy || index === 0}
                aria-label="上一版"
              >
                ‹
              </button>
              <span className="num">
                {index + 1}/{list.length}
              </span>
              <button
                className="ver-step"
                type="button"
                onClick={() => onSwitchVersion(msg, list[index + 1].branch_num)}
                disabled={busy || index === list.length - 1}
                aria-label="下一版"
              >
                ›
              </button>
            </span>
          )}
        </div>
      )}
    </article>
  )
}
