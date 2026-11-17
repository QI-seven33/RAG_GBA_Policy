import type { ChatEvent, ChatRuntime, HistoryMessage } from './chat'

type ToolEvent = Extract<ChatEvent, { type: 'tool_call' | 'tool_result' }>

/** 兼容旧服务只返回 tool_call/tool_result 的 SSE，不把缺少 runtime 当成未使用工具。 */
export function recordToolEvent(runtime: ChatRuntime, event: ToolEvent): ChatRuntime {
  const steps = runtime.steps.map(step => ({ ...step }))
  let index = steps.findIndex(step => step.name === event.name && step.status === 'running')
  if (event.type === 'tool_result' && index < 0) {
    for (let i = steps.length - 1; i >= 0; i -= 1) {
      if (steps[i].name === event.name) { index = i; break }
    }
  }
  if (index < 0) {
    steps.push({ id: `legacy-tool-${steps.length}`, name: event.name, query: '', status: 'running',
      sources: [], evidence: 'unknown', latencyMs: null })
    index = steps.length - 1
  }
  if (event.type === 'tool_result') {
    steps[index] = { ...steps[index], status: 'done', sources: event.sources, evidence: event.evidence }
  }
  return { ...runtime, phase: event.type === 'tool_call' ? 'searching' : 'thinking', steps }
}

/** 新协议是权威数据；缺失的条目保留旧事件已经确认的记录。 */
export function mergeRuntime(previous: ChatRuntime, incoming: ChatRuntime): ChatRuntime {
  if (incoming.steps.some(step => step.name === 'stored_sources')
    && previous.steps.some(step => step.name !== 'stored_sources')) return previous
  return { ...incoming, startedAt: incoming.startedAt ?? previous.startedAt,
    elapsedMs: incoming.elapsedMs ?? previous.elapsedMs,
    steps: [...incoming.steps, ...previous.steps.slice(incoming.steps.length)] }
}

/** 旧历史仅有来源时，如实展示已保存来源，不伪造调用次数、检索词或总耗时。 */
export function runtimeFromHistory(message: HistoryMessage): ChatRuntime | undefined {
  if (message.runtime?.steps.length || !message.sources?.length) return message.runtime
  return {
    status: message.runtime?.status ?? 'done', phase: message.runtime?.phase ?? 'done',
    startedAt: message.runtime?.startedAt ?? null, elapsedMs: message.runtime?.elapsedMs ?? null,
    steps: [{ id: 'stored-sources', name: 'stored_sources', query: '', status: 'done',
      sources: message.sources, evidence: message.evidenceStatus ?? 'found', latencyMs: null }],
  }
}
