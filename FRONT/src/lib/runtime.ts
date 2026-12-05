import type { ChatEvent, ChatRuntime, HistoryMessage, ReasoningStep } from './chat'

type ToolEvent = Extract<ChatEvent, { type: 'tool_call' | 'tool_result' }>

/** 兼容旧服务只返回 tool_call/tool_result 的 SSE，不把缺少 runtime 当成未使用工具。 */
export function recordToolEvent(runtime: ChatRuntime, event: ToolEvent, textLength = 0): ChatRuntime {
  const steps = runtime.steps.map(step => ({ ...step }))
  let index = event.type === 'tool_result'
    ? steps.findIndex(step => step.name === event.name && step.status === 'running') : -1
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
  return { ...closeReasoning(runtime), answerStart: event.type === 'tool_call' ? textLength : runtime.answerStart,
    phase: event.type === 'tool_call' ? 'searching' : 'thinking', steps }
}

/** 新协议是权威数据；缺失的条目保留旧事件已经确认的记录。 */
export function mergeRuntime(previous: ChatRuntime, incoming: ChatRuntime): ChatRuntime {
  if (incoming.steps.some(step => step.name === 'stored_sources')
    && previous.steps.some(step => step.name !== 'stored_sources')) return previous
  // 思考过程：服务端落盘的版本会被截断，前端流式收到的更全，取长的那份
  const previousReasoning = previous.reasoning ?? ''
  const incomingReasoning = incoming.reasoning ?? ''
  return { ...incoming, startedAt: incoming.startedAt ?? previous.startedAt,
    elapsedMs: incoming.elapsedMs ?? previous.elapsedMs,
    answerStart: incoming.answerStart ?? previous.answerStart,
    reasoning: incomingReasoning.length >= previousReasoning.length ? incomingReasoning : previousReasoning,
    reasoningSteps: mergeReasoningSteps(previous.reasoningSteps, incoming.reasoningSteps),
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


export function closeReasoning(runtime: ChatRuntime, status: ReasoningStep['status'] = 'done'): ChatRuntime {
  return { ...runtime, reasoningSteps: runtime.reasoningSteps?.map(step => step.status === 'running' ? { ...step, status } : step) }
}

export function recordReasoning(runtime: ChatRuntime, event: Extract<ChatEvent, { type: 'reasoning' }>): ChatRuntime {
  const afterTools = event.afterTools ?? runtime.steps.length
  const id = event.id ?? `legacy-reasoning-${afterTools}`
  const steps = [...(runtime.reasoningSteps ?? [])]
  const index = steps.findIndex(step => step.id === id)
  if (index < 0) steps.push({ id, afterTools, text: event.content, status: 'running' })
  else steps[index] = { ...steps[index], text: steps[index].text + event.content, status: 'running' }
  return { ...runtime, phase: 'thinking', reasoning: (runtime.reasoning ?? '') + event.content, reasoningSteps: steps }
}

function mergeReasoningSteps(previous: ReasoningStep[] = [], incoming?: ReasoningStep[]): ReasoningStep[] {
  if (!incoming) return previous
  const merged = incoming.map(step => {
    const prior = previous.find(old => old.id === step.id)
    return prior && prior.text.length > step.text.length
      ? { ...step, text: prior.text, truncated: prior.truncated } : step
  })
  return [...merged, ...previous.filter(step => !incoming.some(item => item.id === step.id))]
}
