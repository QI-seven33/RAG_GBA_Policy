import { Fragment, useEffect, useRef, useState } from 'react'
import type { ChatRuntime, RuntimeStep } from '../lib/chat'
import { SourceList } from './SourceList'
import { AnswerBody } from './AnswerBody'

const toolName = (name: string) => name === 'search_policy' ? '检索政策原文'
  : name === 'deepseek_tools_web_search' ? '联网搜索' : name === 'read_attachment' ? '读取附件'
  : name === 'get_previous_turn_state' ? '回看对话记录' : name === 'read_policy_chunk' ? '读取政策片段' : name

function duration(ms: number) {
  const seconds = Math.max(0, ms / 1000)
  return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)}s`
}

/**
 * 思考过程。只在开启思考强度时才有内容；它是模型的草稿，不是回答，
 * 所以默认折叠、单独一块，绝不并进正文（否则复制、引用、来源核对都会串）。
 * 思考期间自动展开并跟随滚动，开始作答后自动收起。
 */
export function ReasoningBlock({ reasoning, running, status, truncated }: { reasoning: string; running: boolean; status?: 'running' | 'done' | 'stopped' | 'error'; truncated?: boolean }) {
  const [open, setOpen] = useState(running)
  const body = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (running) setOpen(true)
    else setOpen(false)
  }, [running])

  useEffect(() => {
    if (!running || !open) return
    const el = body.current
    if (el) el.scrollTop = el.scrollHeight
  }, [reasoning, running, open])

  return (
    <details className="msg-reasoning" open={open} onToggle={event => setOpen(event.currentTarget.open)}>
      <summary>
        <ReasoningIcon live={running} />
        <span>{running ? '正在思考' : status === 'stopped' ? '思考已停止' : status === 'error' ? '思考未完成' : '思考过程'}</span>
        <svg className="runtime-chevron" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">
          <path d="m4 6 4 4 4-4" />
        </svg>
      </summary>
      <div className="msg-reasoning-body" ref={body}>{reasoning}
        {truncated && <p className="reasoning-truncated">历史记录只保留了部分思考内容。</p>}
      </div>
    </details>
  )
}

/** 思考标记：一枚实心四角星，13px 下也能看清轮廓；思考中缓慢呼吸，静止时降到灰色不抢注意力。 */
function ReasoningIcon({ live }: { live: boolean }) {
  return (
    <svg className="reasoning-icon" data-live={live || undefined} viewBox="0 0 16 16" aria-hidden="true">
      <path d="M8 1.15c.19 0 .35.12.41.3l1.2 3.6a.4.4 0 0 0 .25.25l3.6 1.2a.43.43 0 0 1 0 .82l-3.6 1.2a.4.4 0 0 0-.25.25l-1.2 3.6a.43.43 0 0 1-.82 0l-1.2-3.6a.4.4 0 0 0-.25-.25l-3.6-1.2a.43.43 0 0 1 0-.82l3.6-1.2a.4.4 0 0 0 .25-.25l1.2-3.6a.43.43 0 0 1 .41-.3z" />
    </svg>
  )
}

/** 运行链路默认收起；展开状态由 details 自己保留，不随流式片段反复重置。 */
export function MessageRuntime({ runtime, intermediateText = '' }: { runtime: ChatRuntime; intermediateText?: string }) {
  const [expanded, setExpanded] = useState(runtime.status === 'running')
  useEffect(() => setExpanded(runtime.status === 'running'), [runtime.status])
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (runtime.status !== 'running') return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [runtime.status])
  const elapsed = runtime.elapsedMs ?? (runtime.startedAt ? Math.max(0, now - runtime.startedAt) : null)
  const stage = runtime.phase === 'searching' ? '正在检索资料'
    : runtime.phase === 'answering' ? '正在作答' : '正在思考'
  const stateLabel = runtime.status === 'stopped' ? '回答已停止' : runtime.status === 'error' ? '回答未完成' : ''
  const timing = elapsed === null ? '' : `用时 ${duration(elapsed)}`
  const recordLabel = runtime.steps.some(step => step.name === 'stored_sources') ? '已保存来源'
    : ''
  const label = runtime.status === 'running'
    ? [stage, elapsed === null ? '' : `已用时 ${duration(elapsed)}`].filter(Boolean).join(' · ')
    : [stateLabel, timing || '运行记录', recordLabel].filter(Boolean).join(' · ')
  const reasoningSteps = runtime.reasoningSteps ?? []
  const legacyReasoning = !reasoningSteps.length ? runtime.reasoning : ''
  if (!runtime.steps.length && !intermediateText && !reasoningSteps.length && !legacyReasoning) {
    return <div className="msg-runtime"><span>{label}</span></div>
  }
  return (
    <details className="msg-runtime" open={expanded} onToggle={event => setExpanded(event.currentTarget.open)}>
      <summary>
        <span>{label}</span>
        <svg className="runtime-chevron" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">
          <path d="m4 6 4 4 4-4" />
        </svg>
      </summary>
      {intermediateText && <div className="runtime-intermediate">
        <p className="runtime-intermediate-label">过程说明</p>
        <AnswerBody text={intermediateText} streaming={false} />
      </div>}
      <div className="runtime-chain">
        {legacyReasoning && <ReasoningBlock reasoning={legacyReasoning} running={runtime.status === 'running' && runtime.phase === 'thinking'} />}
        {Array.from({ length: runtime.steps.length + 1 }, (_, index) => <Fragment key={index}>
          {reasoningSteps.filter(step => step.afterTools === index).map(step => (
            <ReasoningBlock key={step.id} reasoning={step.text} status={step.status} truncated={step.truncated}
              running={runtime.status === 'running' && step.status === 'running'} />
          ))}
          {runtime.steps[index] && <RuntimeStepView step={runtime.steps[index]} />}
        </Fragment>)}
      </div>
    </details>
  )
}

function RuntimeStepView({ step }: { step: RuntimeStep }) {
  return (
    <details className="runtime-step" data-status={step.status} aria-busy={step.status === 'running'}>
      <summary>
        <svg className="runtime-tool-icon" viewBox="0 0 18 18" width="15" height="15" aria-hidden="true">
          <rect x="2" y="2" width="14" height="14" rx="3" />
          <path d="m5 6 3 3-3 3m5 0h3" />
        </svg>
        <span className="runtime-step-title">{step.name === 'stored_sources' ? '已保存的检索来源' : `${step.status === 'running' ? '正在' : step.status === 'error' ? '未能完成' : step.status === 'stopped' ? '未完成' : '已'}${toolName(step.name)}`}</span>
        <span className="runtime-query">{step.query}</span>
        <svg className="runtime-step-chevron" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="m6 4 4 4-4 4" /></svg>
      </summary>
      <div className="runtime-step-body">
        {step.query && <p className="runtime-query-full">{step.query}</p>}
        {step.name === 'stored_sources' && <p>旧记录仅保存了来源，未记录完整调用链路。</p>}
        {step.detail && <pre className="runtime-attachment-detail">{step.detail}</pre>}
        {step.name !== 'read_attachment' && <SourceList sources={step.sources} evidence={step.evidence} />}
        {step.status === 'error' && <p>这次工具调用未能完成。</p>}
      </div>
    </details>
  )
}
