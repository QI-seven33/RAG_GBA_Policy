import { useEffect, useState } from 'react'
import type { ChatRuntime } from '../lib/chat'
import { SourceList } from './SourceList'

const toolName = (name: string) => name === 'search_policy' ? '检索政策原文'
  : name === 'deepseek_tools_web_search' ? '联网搜索' : name === 'read_attachment' ? '读取附件' : name

function duration(ms: number) {
  const seconds = Math.max(0, ms / 1000)
  return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)}s`
}

/** 运行链路默认收起；展开状态由 details 自己保留，不随流式片段反复重置。 */
export function MessageRuntime({ runtime }: { runtime: ChatRuntime }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    if (runtime.status !== 'running') return
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [runtime.status])
  const elapsed = runtime.elapsedMs ?? (runtime.startedAt ? Math.max(0, now - runtime.startedAt) : null)
  const stage = runtime.phase === 'searching' ? '正在检索资料'
    : runtime.phase === 'answering' ? '正在作答' : '正在理解问题'
  return (
    <details className="msg-runtime">
      <summary>
        <span>{runtime.status === 'running' ? stage : elapsed === null ? '运行记录' : `用时 ${duration(elapsed)}`}</span>
        <svg className="runtime-chevron" viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">
          <path d="m4 6 4 4 4-4" />
        </svg>
      </summary>
      <div className="runtime-chain">
        {runtime.steps.length ? runtime.steps.map(step => (
          <details className="runtime-step" key={step.id}>
            <summary>
              <svg className="runtime-tool-icon" viewBox="0 0 18 18" width="15" height="15" aria-hidden="true">
                <rect x="2" y="2" width="14" height="14" rx="3" />
                <path d="m5 6 3 3-3 3m5 0h3" />
              </svg>
              <span className="runtime-step-title">{step.name === 'stored_sources' ? '已保存的检索来源' : `${step.status === 'running' ? '正在' : step.status === 'error' ? '未能完成' : step.status === 'stopped' ? '未完成' : '已'}${toolName(step.name)}`}</span>
              <span className="runtime-query">{step.query}</span>
              {step.latencyMs != null && <span className="runtime-duration">{duration(step.latencyMs)}</span>}
            </summary>
            <div className="runtime-step-body">
              {step.query && <p className="runtime-query-full">{step.query}</p>}
              {step.name === 'stored_sources' && <p>旧记录仅保存了来源，未记录完整调用链路。</p>}
              {step.detail && <pre className="runtime-attachment-detail">{step.detail}</pre>}
              {step.name !== 'read_attachment' && <SourceList sources={step.sources} evidence={step.evidence} />}
              {step.status === 'error' && <p>这次工具调用未能完成。</p>}
            </div>
          </details>
        )) : <p className="runtime-empty">{runtime.status === 'running' ? '正在准备回答…' : '暂无工具调用记录。'}</p>}
      </div>
    </details>
  )
}
