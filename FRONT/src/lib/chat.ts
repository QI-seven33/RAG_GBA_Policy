/**
 * 后端对话接口的客户端。
 *
 * 只做三件事：把问题发出去、把 SSE 帧解析成结构化事件、把服务端异常翻译成
 * 人能看懂的句子。视图层不接触 fetch 与文本分帧。
 *
 * 协议约定（见 BACK/src/gba_policy/api/chat.py）：
 *   event: message      data: {"type":"text","content":"..."}
 *   event: reasoning    data: {"type":"reasoning","content":"..."}  思考模式下的思考过程，不能当正文
 *   event: tool_call    data: {"type":"tool_call","name":"search_policy","status":"running"}
 *   event: tool_result  data: {"type":"tool_result","name":"search_policy","status":"done","sources":[...],"evidence_status":"found"}
 *   event: error        data: 纯文本错误说明
 *   event: done         data: [DONE]
 */

import type { Attachment } from './attachments'

import { apiFetch } from './http'

/** 政策来源。字段来自后端 PolicySource，缺省字段会直接省略。 */
export type ChatSource = {
  url?: string
  source_url?: string
  title?: string | null
  summary?: string | null
  chunk_id?: string
  document_id?: string | null
  policy_no?: string | null
  section_title?: string | null
  city?: string | null
  status?: string | null
}

export type EvidenceStatus = 'found' | 'empty' | 'unknown'

export type RuntimeStep = {
  id: string
  name: string
  query: string
  status: 'running' | 'done' | 'stopped' | 'error'
  sources: ChatSource[]
  evidence: EvidenceStatus
  latencyMs: number | null
  detail?: string
}

export type ModelSettings = {
  model: 'deepseek-flash' | 'deepseek-v4-pro'
  thinking: 'off' | 'low' | 'high' | 'max'
}

export type ContextUsage = {
  inputTokens: number
  outputTokens: number
  usedTokens: number
  limitTokens: number
  model: ModelSettings['model']
  source: 'api'
}

export type ReasoningStep = {
  id: string
  afterTools: number
  text: string
  status: 'running' | 'done' | 'stopped' | 'error'
  truncated?: boolean
}

export type ChatRuntime = {
  status: 'running' | 'done' | 'stopped' | 'error'
  phase: 'thinking' | 'searching' | 'answering' | 'done' | 'stopped' | 'error'
  startedAt: number | null
  elapsedMs: number | null
  /** 最后一段回答在整轮文本中的起点，按 Unicode 码点计数。 */
  answerStart?: number
  model?: ModelSettings['model']
  thinking?: ModelSettings['thinking']
  /** 思考过程。只用于展示，不是回答内容；历史里落盘时会截断。 */
  reasoning?: string
  reasoningSteps?: ReasoningStep[]
  contextUsage?: ContextUsage
  steps: RuntimeStep[]
}

export type ChatEvent =
  | { type: 'text'; content: string }
  | { type: 'reasoning'; content: string; id?: string; afterTools?: number }
  | { type: 'tool_call'; name: string }
  | { type: 'tool_result'; name: string; sources: ChatSource[]; evidence: EvidenceStatus }
  | { type: 'runtime'; runtime: ChatRuntime }
  | { type: 'done' }

export type ChatStreamOptions = {
  threadId: string
  query: string
  attachments?: Attachment[]
  draftId?: string
  settings?: ModelSettings
  signal?: AbortSignal
  onEvent: (event: ChatEvent) => void
  /** 编辑重发 / 重新生成时，后端要求把新分支的版本元数据带回来，否则新消息会另起一组。 */
  version?: VersionArgs
}

export type VersionArgs = {
  humanVersionGroupId?: string | null
  humanVersionNum?: number
  assistantVersionGroupId?: string | null
  assistantVersionNum?: number
}

/** 服务端主动说明的失败。message 已经是可直接展示的中文。 */
export class ChatError extends Error {
  readonly kind: 'network' | 'http' | 'server'

  constructor(kind: 'network' | 'http' | 'server', message: string) {
    super(message)
    this.name = 'ChatError'
    this.kind = kind
  }
}

export function isAbortError(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

/** 浏览器安全上下文（localhost 也算）才有 randomUUID，退回时间戳方案。 */
export function newThreadId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID()
  return `t-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

/**
 * 发起一次流式提问。事件边到边回调，函数在 done 帧、连接结束或出错时 resolve/reject。
 */
export async function streamChat({
  threadId,
  query,
  signal,
  onEvent,
  version,
  attachments,
  draftId,
  settings,
}: ChatStreamOptions): Promise<void> {
  let response: Response
  try {
    response = await apiFetch('/api/chat/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify({
        thread_id: threadId,
        query,
        attachment_ids: attachments?.map(file => file.id) ?? [],
        draft_id: draftId,
        model: settings?.model ?? 'deepseek-flash',
        thinking: settings?.thinking ?? 'off',
        ...(version
          ? {
              human_version_group_id: version.humanVersionGroupId ?? null,
              human_version_num: version.humanVersionNum ?? 0,
              assistant_version_group_id: version.assistantVersionGroupId ?? null,
              assistant_version_num: version.assistantVersionNum ?? 0,
            }
          : {}),
      }),
      signal,
    })
  } catch (error) {
    if (isAbortError(error)) throw error
    throw new ChatError('network', '没有连上后端')
  }

  if (!response.ok) {
    throw new ChatError('http', await readErrorBody(response))
  }
  if (!response.body) {
    throw new ChatError('http', '后端没有返回流式内容')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''

  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break

      // 逐块解码必须带 stream: true，否则一个汉字被切在块边界上会解出乱码。
      buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, '\n')

      let cut = buffer.indexOf('\n\n')
      while (cut !== -1) {
        const frame = buffer.slice(0, cut)
        buffer = buffer.slice(cut + 2)
        handleFrame(frame, onEvent)
        cut = buffer.indexOf('\n\n')
      }
    }

    // 收尾：有些实现最后一帧不带空行。
    if (buffer.trim()) handleFrame(buffer, onEvent)
  } finally {
    reader.releaseLock()
  }
}

/**
 * 请求后端取消该会话正在生成的任务。
 * 前端先 abort 只能断开连接，服务端的图仍会算完，必须显式通知。
 */
export async function stopChat(threadId: string): Promise<void> {
  try {
    await apiFetch('/api/chat/stop', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ thread_id: threadId }),
    })
  } catch {
    /* 停止是尽力而为的动作，失败不该再打扰用户 */
  }
}

// ─────────────────────────────────────────────────────────────
// 会话与版本：非流式接口
// ─────────────────────────────────────────────────────────────

/** 会话列表项。字段与 threads 表一致，时间是 ISO 字符串。 */
export type ThreadSummary = {
  thread_id: string
  workspace_id: string
  title: string
  created_at: string
  updated_at: string
  pinned: boolean
  active_leaf_thread_id: string | null
}

/** 历史消息。后端会把这一轮检索到的来源挂在最后一条回答上。 */
export type HistoryMessage = {
  messageId: string | null
  versionGroupId: string | null
  versionNum: number
  role: 'user' | 'assistant'
  attachments?: Attachment[]
  text: string
  createdAt: number | null
  sources?: ChatSource[]
  evidenceStatus?: EvidenceStatus
  sourcesVisible?: boolean
  runtime?: ChatRuntime
  phase?: 'done' | 'stopped' | 'error'
  error?: string
}

export type HistoryPage = {
  messages: HistoryMessage[]
  has_more: boolean
  next_cursor: number | null
  total: number
  active_leaf_thread_id: string | null
}

export type VersionEntry = {
  branch_num: number
  hidden_thread_id: string
  kind: string
}

/** 编辑重发 / 重新生成的结果，字段用于随后那一轮流式请求。 */
export type BranchResult = {
  query: string
  attachments?: Attachment[]
  exec_thread_id: string
  branch_num: number
  version_group_id: string
  human_version_group_id: string
  human_version_num: number
  assistant_version_group_id: string
  assistant_version_num: number
}

type Envelope<T> = {
  data?: T
  message?: string
  status?: string
  description?: string | null
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await apiFetch(path, init)
  } catch {
    throw new ChatError('network', '没有连上后端')
  }

  const text = await response.text()
  const body = parseJson(text) as Envelope<T> | null

  if (!response.ok) {
    const message = body?.message || body?.description || `后端返回 HTTP ${response.status}`
    throw new ChatError('http', String(message))
  }
  if (body && typeof body.status === 'string' && body.status !== 'SUCCESS') {
    throw new ChatError('server', body.message || '服务端没有完成这次请求')
  }

  return (body?.data ?? {}) as T
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export async function listThreads(): Promise<ThreadSummary[]> {
  const data = await request<{ threads: ThreadSummary[] }>(
    '/api/chat/threads',
  )
  return data.threads ?? []
}

/** 标题模糊搜索；关键词为空时后端返回全部。 */
export async function searchThreads(keyword: string): Promise<ThreadSummary[]> {
  const data = await request<{ threads: ThreadSummary[] }>(
    `/api/chat/threads/search?q=${encodeURIComponent(keyword)}`,
  )
  return data.threads ?? []
}

export async function loadHistory(
  threadId: string,
  options: { limit?: number; before?: number | null } = {},
): Promise<HistoryPage> {
  return request<HistoryPage>(
    '/api/chat/history',
    json('POST', {
      thread_id: threadId,
      limit: options.limit ?? 30,
      before: options.before ?? null,
    }),
  )
}

export async function renameThread(threadId: string, title: string): Promise<void> {
  await request('/api/chat/thread/title', json('PATCH', { thread_id: threadId, title }))
}

export async function pinThread(threadId: string, pinned: boolean): Promise<void> {
  await request('/api/chat/thread/pin', json('PATCH', { thread_id: threadId, pinned }))
}

export async function deleteThread(threadId: string): Promise<void> {
  await request('/api/chat/thread', json('DELETE', { thread_id: threadId }))
}

/**
 * 从当前 active leaf 分叉：编辑某条提问，或重新生成某条回答。
 * 后端会新建 hidden thread 并把 active leaf 指过去，随后直接调 stream 即可。
 */
export async function createBranch(
  kind: 'edit' | 'regenerate',
  threadId: string,
  messageId: string,
  newContent?: string,
): Promise<BranchResult> {
  const path = kind === 'edit' ? '/api/chat/edit-resend' : '/api/chat/regenerate'
  const body =
    kind === 'edit'
      ? { thread_id: threadId, message_id: messageId, new_content: newContent ?? '' }
      : { thread_id: threadId, message_id: messageId }

  return request<BranchResult>(path, json('POST', body))
}

export async function getVersions(threadId: string): Promise<Record<string, VersionEntry[]>> {
  const data = await request<{ versions: Record<string, VersionEntry[]> }>(
    `/api/chat/thread/${encodeURIComponent(threadId)}/versions`,
  )
  return data.versions ?? {}
}

/** 切换 active leaf，返回该分支的完整消息（尚未分页）。 */
export async function switchVersion(
  threadId: string,
  versionGroupId: string,
  branchNum: number,
): Promise<{ messages: HistoryMessage[] }> {
  return request<{ messages: HistoryMessage[] }>(
    '/api/chat/version/switch',
    json('POST', {
      thread_id: threadId,
      version_group_id: versionGroupId,
      branch_num: branchNum,
    }),
  )
}

// ─────────────────────────────────────────────────────────────
// SSE 帧解析
// ─────────────────────────────────────────────────────────────

function handleFrame(frame: string, onEvent: (event: ChatEvent) => void) {
  let event = ''
  const data: string[] = []

  for (const line of frame.split('\n')) {
    if (!line || line.startsWith(':')) continue
    if (line.startsWith('event:')) {
      event = line.slice(6).trim()
    } else if (line.startsWith('data:')) {
      data.push(line.slice(5).replace(/^ /, ''))
    }
  }

  const payload = data.join('\n')
  if (!payload) return

  if (event === 'error') {
    throw new ChatError('server', readableError(payload))
  }
  if (event === 'done') {
    onEvent({ type: 'done' })
    return
  }
  if (event === 'message') {
    const parsed = parseJson(payload)
    if (parsed && typeof parsed.content === 'string' && parsed.content) {
      onEvent({ type: 'text', content: parsed.content })
    }
    return
  }
  if (event === 'reasoning') {
    const parsed = parseJson(payload)
    if (parsed && typeof parsed.content === 'string' && parsed.content) {
      onEvent({ type: 'reasoning', content: parsed.content,
        id: typeof parsed.id === 'string' ? parsed.id : undefined,
        afterTools: typeof parsed.afterTools === 'number' ? parsed.afterTools : undefined })
    }
    return
  }
  if (event === 'runtime') {
    const parsed = parseJson(payload)
    const runtime = parsed?.runtime as ChatRuntime | undefined
    if (runtime && Array.isArray(runtime.steps)) onEvent({ type: 'runtime', runtime })
    return
  }
  if (event === 'tool_call') {
    const parsed = parseJson(payload)
    onEvent({ type: 'tool_call', name: typeof parsed?.name === 'string' ? parsed.name : '' })
    return
  }
  if (event === 'tool_result') {
    const parsed = parseJson(payload)
    const sources = Array.isArray(parsed?.sources) ? (parsed.sources as ChatSource[]) : []
    const evidence = parsed?.evidence_status
    onEvent({
      type: 'tool_result',
      name: typeof parsed?.name === 'string' ? parsed.name : '',
      sources,
      evidence: evidence === 'found' || evidence === 'empty' ? evidence : 'unknown',
    })
  }
}

function parseJson(text: string): Record<string, unknown> | null {
  try {
    const value: unknown = JSON.parse(text)
    return typeof value === 'object' && value !== null ? (value as Record<string, unknown>) : null
  } catch {
    return null
  }
}

/** error 帧的正常形态是纯文本，兼容后端某天改回 JSON 包装。 */
function readableError(payload: string): string {
  if (payload.trim() === '[DONE]') return '这一轮没有完成'
  const parsed = parseJson(payload)
  if (parsed) {
    const message = parsed.message ?? parsed.detail ?? parsed.description
    if (typeof message === 'string' && message.trim()) return message.trim()
    return '这一轮没有完成'
  }
  return payload.trim()
}

/** 非 2xx 时后端返回 ResponseModel：{ data, status, message, error_code, description } */
async function readErrorBody(response: Response): Promise<string> {
  const fallback = `后端返回 HTTP ${response.status}`
  try {
    const text = await response.text()
    const parsed = parseJson(text)
    const message = parsed?.message
    const description = parsed?.description
    if (typeof message === 'string' && message.trim()) return message.trim()
    if (typeof description === 'string' && description.trim()) return description.trim()
    if (text.trim() && !text.trim().startsWith('<')) return text.trim().slice(0, 200)
  } catch {
    /* 读不出来就用状态码 */
  }
  return fallback
}
