import { useEffect, useRef, useState } from 'react'
import { MessageItem } from './MessageItem'
import type { Msg } from '../lib/messages'
import type { VersionEntry } from '../lib/chat'

export type LoadState = 'idle' | 'loading' | 'ready' | 'error'

/**
 * 一段对话。滚动只在用户贴着底部时跟随，往上翻读历史时不打断；
 * 载入更早的消息前先记下高度，插入后再补回滚动位置。
 */
export function ChatThread({
  title,
  meta,
  messages,
  versions,
  busy,
  locked,
  note,
  historyState,
  historyError,
  hasMore,
  loadingMore,
  seeds,
  onSend,
  onStop,
  onNew,
  onRetryHistory,
  onLoadMore,
  onRegenerate,
  onEdit,
  onSwitchVersion,
  onCopy,
  onOpenSidebar,
}: {
  title: string
  meta: string
  messages: Msg[]
  versions: Record<string, VersionEntry[]>
  busy: boolean
  /** 正在切换版本之类，只锁消息操作，不改变输入区的“停止”语义 */
  locked: boolean
  note: string | null
  historyState: LoadState
  historyError: string | null
  hasMore: boolean
  loadingMore: boolean
  seeds: string[]
  onSend: (text: string) => void
  onStop: () => void
  onNew: () => void
  onRetryHistory: () => void
  onLoadMore: () => Promise<void> | void
  onRegenerate: (msg: Msg) => void
  onEdit: (msg: Msg, text: string) => void
  onSwitchVersion: (msg: Msg, branchNum: number) => void
  onCopy: (text: string) => void
  onOpenSidebar: () => void
}) {
  const [value, setValue] = useState('')
  const body = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const stick = useRef(true)

  // 输入框跟着内容长高，最多五行
  useEffect(() => {
    const el = input.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 132)}px`
  }, [value])

  useEffect(() => {
    const el = body.current
    if (el && stick.current) el.scrollTop = el.scrollHeight
  }, [messages, note])

  useEffect(() => {
    stick.current = true
    const el = body.current
    if (el) el.scrollTop = el.scrollHeight
  }, [title])

  const send = () => {
    const text = value.trim()
    if (!text || busy) return
    setValue('')
    stick.current = true
    onSend(text)
  }

  const loadMore = async () => {
    const el = body.current
    if (!el || loadingMore) return
    const distance = el.scrollHeight - el.scrollTop
    stick.current = false
    await onLoadMore()
    // 两次 rAF：等 React 提交完、浏览器量完布局，再把滚动位置补回去。
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        const node = body.current
        if (node) node.scrollTop = node.scrollHeight - distance
      })
    })
  }

  const idle = messages.length === 0 && historyState !== 'loading'

  return (
    <section className="ws-main" aria-label="政策问答">
      <header className="ws-thread-head">
        <button
          className="ws-icon ws-menu-btn"
          type="button"
          onClick={onOpenSidebar}
          aria-label="打开会话列表"
        >
          ☰
        </button>

        <div className="ws-thread-title">
          <h1>{title}</h1>
          <p>{meta}</p>
        </div>

        <div className="ws-thread-actions">
          {messages.length > 0 && (
            <button className="chat-tool" type="button" onClick={onNew}>
              新对话
            </button>
          )}
        </div>
      </header>

      <div
        className="chat-body"
        ref={body}
        data-lenis-prevent
        aria-busy={busy}
        onScroll={() => {
          const el = body.current
          if (!el) return
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 90
        }}
      >
        <div className="ws-log">
          {hasMore && (
            <button
              className="ws-more"
              type="button"
              onClick={() => void loadMore()}
              disabled={loadingMore}
            >
              {loadingMore ? '正在读取…' : '载入更早的消息'}
            </button>
          )}

          {historyState === 'loading' && (
            <div className="ws-skeleton" aria-label="正在读取会话">
              <i />
              <i />
              <i />
            </div>
          )}

          {historyState === 'error' && (
            <div className="ws-history-error">
              <p>{historyError || '这段会话没能读出来'}</p>
              <button className="msg-act" type="button" onClick={onRetryHistory}>
                重试
              </button>
            </div>
          )}

          {idle && (
            <div className="chat-empty ws-empty">
              <span className="label">Ask · 政策问答</span>
              <h3>从一个具体的问题开始</h3>
              <p>
                写明城市、身份和打算，比只写政策名字更容易得到有用的回答。
                回答下方会列出检索到的政策原文，可回到文件核对。
              </p>
              <div className="chat-seeds">
                {seeds.map(question => (
                  <button
                    className="chat-seed"
                    type="button"
                    key={question}
                    onClick={() => {
                      stick.current = true
                      onSend(question)
                    }}
                  >
                    {question}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map(message => (
            <MessageItem
              key={message.key}
              msg={message}
              versions={versions}
              busy={busy || locked}
              onRegenerate={onRegenerate}
              onEdit={onEdit}
              onSwitchVersion={onSwitchVersion}
              onCopy={onCopy}
            />
          ))}

          {note && (
            <span className="msg-tools">
              <i aria-hidden="true" />
              {note}
            </span>
          )}
        </div>
      </div>

      <div className="chat-foot ws-compose">
        <form
          className="chat-form"
          onSubmit={event => {
            event.preventDefault()
            if (busy) onStop()
            else if (!locked) send()
          }}
        >
          <label className="sr-only" htmlFor="ws-input">
            继续提问
          </label>
          <textarea
            className="chat-input"
            id="ws-input"
            ref={input}
            rows={1}
            value={value}
            onChange={event => setValue(event.target.value)}
            onKeyDown={event => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault()
                if (!busy && !locked) send()
              }
            }}
            placeholder={locked ? '正在准备新版本…' : busy ? '正在回答…' : '继续问，或换一个问题…'}
            autoComplete="off"
          />
          {busy ? (
            <button className="chat-send" type="button" onClick={onStop} aria-label="停止生成">
              <span className="chat-send-stop" aria-hidden="true" />
            </button>
          ) : (
            <button
              className="chat-send"
              type="submit"
              disabled={!value.trim() || locked}
              aria-label="发送"
            >
              ↑
            </button>
          )}
        </form>
        <p className="chat-hint">回答仅供参考，请以主管部门发布的原文为准</p>
      </div>
    </section>
  )
}
