import { useEffect, useRef, useState } from 'react'
import { AttachmentCards } from './AttachmentCards'
import { ATTACHMENT_ACCEPT, LONG_TEXT, textFile } from '../lib/attachments'
import type { DraftAttachment } from '../lib/useAttachmentDraft'
import { MessageItem } from './MessageItem'
import { ConversationMap } from './ConversationMap'
import type { Msg } from '../lib/messages'
import type { VersionEntry, ModelSettings, ContextUsage } from '../lib/chat'
import { ComposerControls } from './ComposerControls'
import { useUi } from '../lib/uiLanguage'

export type LoadState = 'idle' | 'loading' | 'ready' | 'error'

/**
 * 一段对话。
 *
 * 滚动只在用户贴着底部时跟随，往上翻读历史时不打断；载入更早的消息前
 * 先记下高度，插入后再补回滚动位置。离开底部超过一屏时，右下角浮出回底按钮——
 * 比把滚动条画粗更安静。
 */
export function ChatThread({
  needsApiKey,
  onSignIn,
  title,
  modelSettings, onModelSettings, contextUsage,
  draft,
  onDraftChange,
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
  onRetryHistory,
  onLoadMore,
  onRegenerate,
  onEdit,
  onSwitchVersion,
  onCopy,
  onOpenSidebar,
  onToggleSide,
  attachmentDrafts, attachmentsReady, onFiles, onRemoveAttachment, onReplaceAttachment, onAttachmentError,
}: {
  needsApiKey: boolean
  onSignIn?: () => void
  title: string
  modelSettings: ModelSettings
  onModelSettings: (settings: ModelSettings) => void
  contextUsage?: ContextUsage
  draft: string
  onDraftChange: (text: string) => void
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
  onRetryHistory: () => void
  onLoadMore: () => Promise<void> | void
  onRegenerate: (msg: Msg) => void
  onEdit: (msg: Msg, text: string) => void
  onSwitchVersion: (msg: Msg, branchNum: number) => void
  onCopy: (text: string) => void
  /** 窄屏走抽屉，桌面走整列收起，两个入口各自一份按钮 */
  onOpenSidebar: () => void
  onToggleSide: () => void
  attachmentDrafts: DraftAttachment[]
  attachmentsReady: boolean
  onFiles: (files: File[]) => void
  onRemoveAttachment: (key: string) => void
  onReplaceAttachment: (key: string, file: File) => void
  onAttachmentError: (message: string) => void
}) {
  const { tr } = useUi()
  const [away, setAway] = useState(false)
  const body = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const root = useRef<HTMLElement>(null)
  const compose = useRef<HTMLDivElement>(null)
  const stick = useRef(true)

  // 输入区是浮在会话之上的，正文底部要让出它的高度；
  // 输入框会长高，所以实测而不是写死。
  useEffect(() => {
    const el = compose.current
    const host = root.current
    if (!el || !host) return
    const apply = () => {
      host.style.setProperty('--compose-h', `${Math.round(el.offsetHeight)}px`)
      // 输入卡长高时，贴底阅读的位置也随之让开；上翻历史时保持原位。
      if (stick.current && body.current) body.current.scrollTop = body.current.scrollHeight
    }
    apply()
    const ro = new ResizeObserver(apply)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  // 输入框跟着内容长高，最多五行
  useEffect(() => {
    const el = input.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`
  }, [draft])

  useEffect(() => {
    const el = body.current
    if (el && stick.current) el.scrollTop = el.scrollHeight
  }, [messages, note])

  useEffect(() => {
    stick.current = true
    setAway(false)
    const el = body.current
    if (el) el.scrollTop = el.scrollHeight
  }, [title])

  const send = () => {
    const text = draft.trim()
    if ((!text && !attachmentDrafts.length) || busy || !attachmentsReady) return
    stick.current = true
    onSend(text)
  }

  const toBottom = () => {
    const el = body.current
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
    stick.current = true
    setAway(false)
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
    <section className="ws-main" aria-label="青年就业政策问答" ref={root}>
      <header className="ws-thread-head">
        {/* 桌面：侧栏收起后补一个开关；窄屏：抽屉入口常驻。两者由样式表切换 */}
        <button
          className="ws-icon ws-toggle-main"
          type="button"
          onClick={onToggleSide}
          aria-label="展开会话列表"
          title="展开会话列表"
        >
          <IconPanel />
        </button>

        <button
          className="ws-icon ws-menu-btn"
          type="button"
          onClick={onOpenSidebar}
          aria-label={tr('打开会话列表', '開啟對話清單', 'Open chat list')}
          title={tr('打开会话列表', '開啟對話清單', 'Open chat list')}
        >
          <IconPanel />
        </button>

        <h1 className="ws-thread-title">{title}</h1>
      </header>

      <div className="ws-stream">
        <ConversationMap messages={messages} canvasRef={body} />
        <div
          className="chat-body"
          ref={body}
          data-lenis-prevent
          aria-busy={busy}
          onScroll={() => {
            const el = body.current
            if (!el) return
            const distance = el.scrollHeight - el.scrollTop - el.clientHeight
            stick.current = distance < 90
            setAway(distance > 240)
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
                {loadingMore ? tr('正在读取…', '正在載入…', 'Loading…') : tr('载入更早的消息', '載入較早的訊息', 'Load earlier messages')}
              </button>
            )}

            {historyState === 'loading' && (
              <div className="ws-skeleton" aria-label={tr('正在读取会话', '正在載入對話', 'Loading chat')}>
                <i />
                <i />
                <i />
              </div>
            )}

            {historyState === 'error' && (
              <div className="ws-history-error">
                <p>{historyError || '这段会话没能读出来'}</p>
                <button className="msg-act" type="button" onClick={onRetryHistory}>
                  {tr('重试', '重試', 'Retry')}
                </button>
              </div>
            )}

            {idle && (
              <div className="chat-empty ws-empty">
                <h3>{tr('想了解哪项青年就业政策？', '想了解哪項青年就業政策？', 'Which youth employment policy would you like to explore?')}</h3>
                <p>{tr('说出城市、毕业时间和就业情况，一起核对适用条件、补贴对象与办理流程。', '說出城市、畢業時間和就業情況，一起核對適用條件、補貼對象與辦理流程。', 'Share your city, graduation date and employment status to check eligibility and application steps.')}</p>
                <div className="chat-seeds">
                  {seeds.map(question => (
                    <button
                      className="chat-seed"
                      type="button"
                      key={question}
                      onClick={() => {
                        stick.current = true
                        onDraftChange(question)
                        input.current?.focus()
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

        {away && (
          <button className="ws-jump" type="button" onClick={toBottom} aria-label={tr('回到底部', '返回底部', 'Go to bottom')}>
            <IconDown />
          </button>
        )}
      </div>

      <div className="chat-foot ws-compose" ref={compose}>
        {needsApiKey && <p className="chat-key-notice">
          <a href="#/settings?section=deepseek">{tr('填写 DeepSeek API Key', '填寫 DeepSeek API Key', 'Add your DeepSeek API key')}</a>
          {' '}{tr('后即可发送消息。', '後即可傳送訊息。', 'to send messages.')}
        </p>}
        <form
          className="chat-form"
          onDragOver={event => { if (event.dataTransfer.types.includes('Files')) event.preventDefault() }}
          onDrop={event => {
            if (!event.dataTransfer.files.length) return
            event.preventDefault()
            if (!locked && !busy) onFiles(Array.from(event.dataTransfer.files))
          }}
          onSubmit={event => {
            event.preventDefault()
            if (busy) onStop()
            else if (!locked) send()
          }}
        >
          <input className="sr-only" ref={fileInput} type="file" multiple accept={ATTACHMENT_ACCEPT} tabIndex={-1} aria-label="选择附件文件"
            onChange={event => { if (event.target.files) onFiles(Array.from(event.target.files)); event.target.value = '' }}/>
          <AttachmentCards drafts={attachmentDrafts} onRemove={onRemoveAttachment} onReplace={onReplaceAttachment} onError={onAttachmentError}/>
          <label className="sr-only" htmlFor="ws-input">
            {tr('继续提问', '繼續提問', 'Ask another question')}
          </label>
          <textarea
            className="chat-input"
            id="ws-input"
            ref={input}
            rows={1}
            value={draft}
            onChange={event => onDraftChange(event.target.value)}
            onPaste={event => {
              const files = Array.from(event.clipboardData.files)
              if (files.length) { event.preventDefault(); if (!locked && !busy) onFiles(files); return }
              const text = event.clipboardData.getData('text/plain')
              if (!onSignIn && text.length > LONG_TEXT) {
                event.preventDefault()
                onFiles([textFile(text)])
                onAttachmentError('长文本已转为附件，可点击卡片查看和编辑')
              }
            }}
            onKeyDown={event => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault()
                if (!busy && !locked) send()
              }
            }}
            placeholder={locked ? tr('正在准备新版本…', '正在準備新版本…', 'Preparing a new version…') : busy ? tr('正在回答…', '正在回答…', 'Answering…') : tr('发消息或输入问题…', '傳送訊息或輸入問題…', 'Type your message…')}
            autoComplete="off"
          />
          <div className="chat-tools">
            <button
              className="chat-attach"
              type="button"
              onClick={() => { if (onSignIn) onSignIn(); else fileInput.current?.click() }}
              disabled={busy || locked}
              aria-label={tr('添加附件', '新增附件', 'Attach files')}
              title={tr('添加附件', '新增附件', 'Attach files')}
            >
              <IconPlus />
            </button>

            <ComposerControls settings={modelSettings} onChange={onModelSettings} usage={contextUsage} disabled={busy || locked} />
            {busy ? (
              <button className="chat-send" type="button" onClick={onStop} aria-label={tr('停止生成', '停止生成', 'Stop generating')}>
                <span className="chat-send-stop" aria-hidden="true" />
              </button>
            ) : (
              <button
                className="chat-send"
                type="submit"
                disabled={(!draft.trim() && !attachmentDrafts.length) || !attachmentsReady || locked}
                aria-label={tr('发送', '傳送', 'Send')}
              >
                <IconArrowUp />
              </button>
            )}
          </div>
        </form>
        <p className="chat-disclaimer">{tr('回答仅供参考，请以主管部门发布的原文为准', '回答僅供參考，請以主管部門發佈的原文為準', 'Check the official documents for authoritative information.')}</p>
      </div>
    </section>
  )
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
      <rect x="3" y="4" width="18" height="16" rx="4.5" />
      <path d="M9.4 4v16" />
    </svg>
  )
}

function IconPlus() {
  return (
    <svg viewBox="0 0 24 24" width="17" height="17" {...ICON} aria-hidden="true">
      <path d="M12 5.5v13M5.5 12h13" />
    </svg>
  )
}

/** 实心箭头上指：发送键是圆的，里面放描边线条会显得空 */
function IconArrowUp() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" aria-hidden="true">
      <path d="M12 3.6 20.6 20a.6.6 0 0 1-.83.79L12 16.7l-7.77 4.09A.6.6 0 0 1 3.4 20Z" />
    </svg>
  )
}

function IconDown() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" {...ICON} aria-hidden="true">
      <path d="M12 5v14M5.5 12.5 12 19l6.5-6.5" />
    </svg>
  )
}
