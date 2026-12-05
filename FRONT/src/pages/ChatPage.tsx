import { useCallback, useEffect, useRef, useState } from 'react'
import { ChatSidebar } from '../components/ChatSidebar'
import { readModelSettings, saveModelSettings } from '../components/ComposerControls'
import type { ModelSettings } from '../lib/chat'
import { ChatThread, type LoadState } from '../components/ChatThread'
import {
  ChatError,
  createBranch,
  deleteThread,
  getVersions,
  isAbortError,
  listThreads,
  loadHistory,
  newThreadId,
  pinThread,
  renameThread,
  searchThreads,
  stopChat,
  streamChat,
  switchVersion,
  type ChatSource,
  type ChatRuntime,
  type EvidenceStatus,
  type HistoryMessage,
  type ThreadSummary,
  type VersionArgs,
  type VersionEntry,
} from '../lib/chat'
import { LONG_TEXT, textFile, type Attachment } from '../lib/attachments'
import { useAttachmentDraft } from '../lib/useAttachmentDraft'
import { fromHistory, type Msg } from '../lib/messages'
import { mergeRuntime, recordToolEvent, runtimeFromHistory, recordReasoning, closeReasoning } from '../lib/runtime'
import { copyText } from '../lib/format'
import type { Account } from '../lib/accounts'
import { accountError, useUi } from '../lib/uiLanguage'
import { navigate, replaceQuery, useRoute } from '../lib/router'
import { sampleQuestions } from '../content'
import '../styles/home.css'
import '../styles/app.css'
import '../styles/attachments.css'

const PAGE = 30
const LAST_THREAD = 'gba:last-thread'
const SIDE_OPEN = 'gba:side-open'

type TurnArgs = {
  query: string
  /** 这一轮之前保留的消息 */
  base: Msg[]
  /** 新提问气泡；重新生成时传 null */
  userText: string | null
  version?: VersionArgs
  attachments?: Attachment[]
  draftId?: string
}

/**
 * 对话工作区。
 *
 * 一条提问的生命周期：先在本地插入气泡与占位回答 → 收 SSE 事件增量渲染 →
 * 结束后用 /api/chat/history 回读一次，把服务端的 messageId / 版本组补到本地。
 * 编辑重发和重新生成会先分叉（后端换 active leaf），再走同一条流式路径。
 */
export function ChatPage({ account, draft, setDraft, onLogout }: {
  account: Account | null; draft: string; setDraft: (value: string) => void; onLogout: () => Promise<void>
}) {
  const route = useRoute()
  const { tr } = useUi()
  const lastThreadKey = account ? `${LAST_THREAD}:${account.id}` : null
  const workspaceId = account?.workspace_id
  const hasApiKey = account?.has_api_key ?? false
  const [modelSettings, setModelSettings] = useState<ModelSettings>(readModelSettings)
  useEffect(() => { saveModelSettings(modelSettings) }, [modelSettings])

  const [threads, setThreads] = useState<ThreadSummary[]>([])
  const [threadsState, setThreadsState] = useState<LoadState>('loading')
  const [threadsError, setThreadsError] = useState<string | null>(null)
  const [keyword, setKeyword] = useState('')

  const [activeId, setActiveId] = useState<string | null>(null)
  const [messages, setMessages] = useState<Msg[]>([])
  const [versions, setVersions] = useState<Record<string, VersionEntry[]>>({})
  const [historyState, setHistoryState] = useState<LoadState>('idle')
  const [historyError, setHistoryError] = useState<string | null>(null)
  const [hasMore, setHasMore] = useState(false)
  const [loadingMore, setLoadingMore] = useState(false)

  const [busy, setBusy] = useState(false)
  const [switching, setSwitching] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  /** 桌面端侧栏是否展开，跨会话记住选择。窄屏走抽屉，不看这个值。 */
  const [sideOpen, setSideOpen] = useState(() => localStorage.getItem(SIDE_OPEN) !== '0')

  const activeRef = useRef<string | null>(null)
  const busyRef = useRef(false)
  const abortRef = useRef<AbortController | null>(null)
  const cursor = useRef<number | null>(null)
  const gen = useRef(0)
  const booted = useRef(false)
  const keywordRef = useRef('')
  const initialDraft = useRef(draft || null)
  const toastTimer = useRef<number | null>(null)

  keywordRef.current = keyword

  const notify = useCallback((text: string) => {
    setToast(text)
    if (toastTimer.current) window.clearTimeout(toastTimer.current)
    toastTimer.current = window.setTimeout(() => setToast(null), 2600)
  }, [])

  const attachmentDraft = useAttachmentDraft(notify)
  const clearAttachments = attachmentDraft.clear
  const requestSignIn = useCallback(() => navigate('/login'), [])

  const fetchThreads = useCallback(
    (search: string) => (search.trim() ? searchThreads(search.trim()) : listThreads()),
    [],
  )

  const refreshThreads = useCallback(
    async (silent = false) => {
      const search = keywordRef.current
      if (!silent) setThreadsState('loading')
      try {
        const list = await fetchThreads(search)
        if (keywordRef.current !== search) return []
        setThreads(list)
        setThreadsState('ready')
        setThreadsError(null)
        return list
      } catch (error) {
        setThreadsState('error')
        setThreadsError(readMessage(error, '会话列表没能读出来'))
        return []
      }
    },
    [fetchThreads],
  )

  /** 把服务端的物理 ID 与版本号贴回本地消息；文本对不上的（报错、中断）原样保留。 */
  const adopt = useCallback((threadId: string, server: HistoryMessage[], markStopped: boolean) => {
    if (activeRef.current !== threadId) return
    setMessages(local => {
      const used = new Set<number>()
      const next = local.map(item => {
        let hit = -1
        for (let i = server.length - 1; i >= 0; i -= 1) {
          if (used.has(i)) continue
          const candidate = server[i]
          if (candidate.role !== item.role) continue
          // 重新生成会换物理 ID，但用户消息的版本组/版本号不变。
          const same = item.messageId ? candidate.messageId === item.messageId ||
            Boolean(item.versionGroupId && candidate.versionGroupId === item.versionGroupId && candidate.versionNum === item.versionNum) :
            (candidate.text === item.text && (candidate.attachments ?? []).map(file => file.id).join() === (item.attachments ?? []).map(file => file.id).join()) ||
            (item.role === 'assistant' &&
              candidate.text &&
              item.text &&
              candidate.text.startsWith(item.text.slice(0, 24)))
          if (!same) continue
          hit = i
          break
        }
        if (hit === -1) return item
        used.add(hit)
        const source = server[hit]
        const recoveredRuntime = runtimeFromHistory(source)
        return {
          ...item,
          key: item.key,
          messageId: source.messageId,
          versionGroupId: source.versionGroupId,
          versionNum: source.versionNum,
          sources: item.sources.length ? item.sources : (source.sources ?? []),
          evidence: item.evidence ?? source.evidenceStatus ?? null,
          createdAt: source.createdAt ?? item.createdAt,
          attachments: source.attachments ?? item.attachments,
          runtime: recoveredRuntime ? mergeRuntime(item.runtime ?? recoveredRuntime, recoveredRuntime) : item.runtime,
          sourcesVisible: item.phase === 'stopped' ? false : source.sourcesVisible ?? item.sourcesVisible,
        }
      })

      if (!markStopped) return next
      const last = next.length - 1
      if (last < 0 || next[last].role !== 'assistant') return next
      return next.map((item, index) =>
        index === last ? { ...item, phase: 'stopped' as const, sourcesVisible: false } : item,
      )
    })
  }, [])

  /** 一轮结束后回读：补 ID、补来源、刷新侧栏时间。 */
  const settle = useCallback(
    async (threadId: string, token: number, stopped: boolean) => {
      if (activeRef.current !== threadId) return
      try {
        const [page, versionMap] = await Promise.all([
          loadHistory(threadId, { limit: 100 }),
          getVersions(threadId).catch(() => null),
        ])
        if (activeRef.current !== threadId || gen.current !== token || busyRef.current) return
        adopt(threadId, page.messages, stopped)
        if (versionMap) setVersions(versionMap)
        setHistoryState('ready')
        setHistoryError(null)
      } catch {
        /* 回读失败不影响已经渲染出来的内容 */
      }
      void refreshThreads(true)
    },
    [adopt, refreshThreads],
  )

  const openThread = useCallback(
    async (threadId: string) => {
      if (!lastThreadKey) return
      if (busyRef.current) {
        abortRef.current?.abort()
        void stopChat(activeRef.current ?? threadId)
      }
      activeRef.current = threadId
      clearAttachments()
      setActiveId(threadId)
      localStorage.setItem(lastThreadKey, threadId)
      setMessages([])
      setVersions({})
      setNote(null)
      setHasMore(false)
      cursor.current = null
      setHistoryState('loading')
      setHistoryError(null)

      try {
        const [page, versionMap] = await Promise.all([
          loadHistory(threadId, { limit: PAGE }),
          getVersions(threadId).catch(() => ({})),
        ])
        if (activeRef.current !== threadId) return
        setMessages(page.messages.map(fromHistory))
        setHasMore(page.has_more)
        cursor.current = page.next_cursor
        setVersions(versionMap)
        setHistoryState('ready')
      } catch (error) {
        if (activeRef.current !== threadId) return
        setHistoryState('error')
        setHistoryError(readMessage(error, '这段会话没能读出来'))
      }
    },
    [clearAttachments, lastThreadKey],
  )

  const startNew = useCallback(() => {
    if (busyRef.current) {
      abortRef.current?.abort()
      void stopChat(activeRef.current ?? '')
    }
    gen.current += 1
    activeRef.current = null
    setActiveId(null)
    setDraft('')
    clearAttachments()
    setMessages([])
    setVersions({})
    setHistoryState('idle')
    setHistoryError(null)
    setHasMore(false)
    setLoadingMore(false)
    setNote(null)
    cursor.current = null
    if (lastThreadKey) localStorage.removeItem(lastThreadKey)
    setSidebarOpen(false)
  }, [clearAttachments, lastThreadKey, setDraft])

  const stop = useCallback(() => {
    const id = activeRef.current
    abortRef.current?.abort()
    if (id) void stopChat(id)
  }, [])

  const runTurn = useCallback(
    async ({ query, base, userText, version, attachments = [], draftId }: TurnArgs) => {
      if (busyRef.current || !lastThreadKey || !workspaceId) return

      const threadId = activeRef.current ?? newThreadId()
      const fresh = activeRef.current === null
      activeRef.current = threadId
      setActiveId(threadId)
      localStorage.setItem(lastThreadKey, threadId)

      const token = gen.current + 1
      gen.current = token

      const answerKey = `local-a-${token}`
      let runtime: ChatRuntime = { status: 'running', phase: 'thinking', startedAt: Date.now(), elapsedMs: null, steps: [] }
      const finishRuntime = (status: 'done' | 'stopped' | 'error'): ChatRuntime => ({
        ...closeReasoning(runtime, status), status, phase: status,
        elapsedMs: runtime.elapsedMs ?? Math.max(0, Date.now() - (runtime.startedAt ?? Date.now())),
        steps: runtime.steps.map(step => step.status === 'running'
          ? { ...step, status: status === 'stopped' ? 'stopped' : 'error' } : step),
      })
      const answer: Msg = {
        key: answerKey,
        messageId: null,
        versionGroupId: null,
        versionNum: 0,
        role: 'assistant',
        text: '',
        sources: [],
        evidence: null,
        phase: 'streaming',
        runtime,
        sourcesVisible: false,
        createdAt: null,
      }
      const question: Msg | null = userText !== null
        ? {
            key: `local-q-${token}`,
            messageId: null,
            versionGroupId: null,
            versionNum: 0,
            role: 'user',
            text: userText,
            attachments,
            sources: [],
            evidence: null,
            phase: 'done',
            createdAt: Date.now(),
          }
        : null

      setMessages([...base, ...(question ? [question] : []), answer])
      setBusy(true)
      busyRef.current = true
      setNote(null)
      setHistoryState('ready')

      if (fresh) {
        const now = new Date().toISOString()
        setThreads(list => [
          {
            thread_id: threadId,
            workspace_id: workspaceId,
            title: (query || attachments[0]?.name || '附件对话').slice(0, 30),
            created_at: now,
            updated_at: now,
            pinned: false,
            active_leaf_thread_id: null,
          },
          ...list,
        ])
      }

      const controller = new AbortController()
      abortRef.current = controller

      let sources: ChatSource[] = []
      let evidence: EvidenceStatus | null = null
      let received = ''
      let stopped = false

      try {
        await streamChat({
          threadId,
          query,
          version,
          attachments,
          draftId,
          settings: modelSettings,
          signal: controller.signal,
          onEvent: event => {
            if (event.type === 'reasoning') {
              runtime = recordReasoning(runtime, event)
              setMessages(list => list.map(item => item.key === answerKey ? { ...item, runtime } : item))
            } else if (event.type === 'text') {
              runtime = closeReasoning(runtime)
              received += event.content
              setNote(null)
              setMessages(list =>
                list.map(item =>
                  item.key === answerKey ? { ...item, text: item.text + event.content, runtime } : item,
                ),
              )
            } else if (event.type === 'runtime') {
              runtime = mergeRuntime(runtime, event.runtime)
              setMessages(list => list.map(item => item.key === answerKey ? { ...item, runtime } : item))
            } else if (event.type === 'tool_call' || event.type === 'tool_result') {
              runtime = recordToolEvent(runtime, event, Array.from(received).length)
              setMessages(list => list.map(item => item.key === answerKey ? { ...item, runtime } : item))
              if (event.type !== 'tool_result') return
              const seen = new Set(sources.map(source => source.chunk_id || source.url || source.title))
              sources = [...sources, ...event.sources.filter(source => !seen.has(source.chunk_id || source.url || source.title))]
              if (event.evidence === 'found' || evidence === null) evidence = event.evidence
            }
          },
        })

        if (!received.trim()) {
          setMessages(list =>
            list.map(item =>
              item.key === answerKey
                ? {
                    ...item,
                    phase: 'error',
                    runtime: finishRuntime('error'),
                    sourcesVisible: false,
                    error:
                      '这一轮没有生成正文，可以重新生成，或把问题拆得更具体一些。',
                    sources,
                    evidence,
                  }
                : item,
            ),
          )
        } else {
          setMessages(list =>
            list.map(item =>
              item.key === answerKey
                ? { ...item, phase: 'done', sources, evidence, runtime: finishRuntime('done'), sourcesVisible: true }
                : item,
            ),
          )
        }
      } catch (error) {
        if (isAbortError(error)) {
          stopped = true
          setMessages(list =>
            list.map(item =>
              item.key === answerKey ? { ...item, phase: 'stopped', runtime: finishRuntime('stopped'), sourcesVisible: false } : item,
            ),
          )
        } else {
          setMessages(list =>
            list.map(item =>
              item.key === answerKey
                ? {
                    ...item,
                    phase: 'error',
                    runtime: finishRuntime('error'),
                    sourcesVisible: false,
                    error: readMessage(error, '这一轮没有完成，请稍后再试'),
                    sources,
                    evidence,
                  }
                : item,
            ),
          )
        }
      } finally {
        abortRef.current = null
        busyRef.current = false
        setBusy(false)
        setNote(null)
      }

      await settle(threadId, token, stopped)
    },
    [settle, modelSettings, lastThreadKey, workspaceId],
  )

  const ask = useCallback(
    (text: string) => {
      const query = text.trim()
      if ((!query && !attachmentDraft.attachments.length) || !attachmentDraft.ready || busyRef.current) return
      if (!workspaceId) { requestSignIn(); return }
      if (!hasApiKey) {
        navigate('/settings?section=deepseek')
        return
      }
      if (query.length > LONG_TEXT) {
        if (attachmentDraft.addFiles([textFile(query)])) setDraft('')
        return
      }
      const attachments = attachmentDraft.attachments
      setDraft('')
      attachmentDraft.clear(false)
      void runTurn({ query, base: messages, userText: query, attachments, draftId: attachmentDraft.draftId })
    },
    [messages, runTurn, attachmentDraft, hasApiKey, workspaceId, requestSignIn, setDraft],
  )

  const regenerate = useCallback(
    async (target: Msg) => {
      const threadId = activeRef.current
      if (!threadId || !target.messageId || busyRef.current) return
      if (!hasApiKey) { navigate('/settings?section=deepseek'); return }
      const index = messages.findIndex(item => item.key === target.key)
      let human = index - 1
      while (human >= 0 && messages[human].role !== 'user') human -= 1
      if (index < 0 || human < 0) return

      try {
        setSwitching(true)
        setNote('正在新建版本')
        const branch = await createBranch('regenerate', threadId, target.messageId)
        setSwitching(false)
        setNote(null)
        await runTurn({
          query: branch.query,
          attachments: branch.attachments,
          base: messages.slice(0, human + 1),
          userText: null,
          version: {
            humanVersionGroupId: branch.human_version_group_id,
            humanVersionNum: branch.human_version_num,
            assistantVersionGroupId: branch.assistant_version_group_id,
            assistantVersionNum: branch.assistant_version_num,
          },
        })
      } catch (error) {
        setSwitching(false)
        setNote(null)
        notify(readMessage(error, '重新生成失败'))
      }
    },
    [messages, notify, runTurn, hasApiKey],
  )

  const editMessage = useCallback(
    async (target: Msg, text: string) => {
      const threadId = activeRef.current
      if (!threadId || !target.messageId || busyRef.current) return
      if (!hasApiKey) { navigate('/settings?section=deepseek'); return }
      const index = messages.findIndex(item => item.key === target.key)
      if (index < 0) return

      try {
        setSwitching(true)
        setNote('正在新建版本')
        const branch = await createBranch('edit', threadId, target.messageId, text)
        setSwitching(false)
        setNote(null)
        await runTurn({
          query: branch.query,
          attachments: branch.attachments,
          base: messages.slice(0, index),
          userText: text,
          version: {
            humanVersionGroupId: branch.human_version_group_id,
            humanVersionNum: branch.human_version_num,
            assistantVersionGroupId: branch.assistant_version_group_id,
            assistantVersionNum: branch.assistant_version_num,
          },
        })
      } catch (error) {
        setSwitching(false)
        setNote(null)
        notify(readMessage(error, '编辑重发失败'))
      }
    },
    [messages, notify, runTurn, hasApiKey],
  )

  const switchTo = useCallback(
    async (target: Msg, branchNum: number) => {
      const threadId = activeRef.current
      if (!threadId || !target.versionGroupId || busyRef.current || switching) return
      setSwitching(true)
      try {
        const data = await switchVersion(threadId, target.versionGroupId, branchNum)
        if (activeRef.current !== threadId) return
        setMessages(data.messages.map(fromHistory))
        setHasMore(false)
        cursor.current = null
        const map = await getVersions(threadId).catch(() => null)
        if (map) setVersions(map)
        notify(`已切换到第 ${branchNum + 1} 版`)
        void refreshThreads(true)
      } catch (error) {
        notify(readMessage(error, '版本切换失败'))
      } finally {
        setSwitching(false)
      }
    },
    [notify, refreshThreads, switching],
  )

  const loadMore = useCallback(async () => {
    const threadId = activeRef.current
    if (!threadId || cursor.current === null || loadingMore) return
    setLoadingMore(true)
    try {
      const page = await loadHistory(threadId, { limit: PAGE, before: cursor.current })
      if (activeRef.current !== threadId) return
      setMessages(list => [...page.messages.map(fromHistory), ...list])
      setHasMore(page.has_more)
      cursor.current = page.next_cursor
    } catch (error) {
      notify(readMessage(error, '更早的消息没能读出来'))
    } finally {
      setLoadingMore(false)
    }
  }, [loadingMore, notify])

  const rename = useCallback(
    async (thread: ThreadSummary, title: string) => {
      const previous = thread.title
      setThreads(list =>
        list.map(item => (item.thread_id === thread.thread_id ? { ...item, title } : item)),
      )
      try {
        await renameThread(thread.thread_id, title)
        notify('标题已更新')
      } catch (error) {
        setThreads(list =>
          list.map(item =>
            item.thread_id === thread.thread_id ? { ...item, title: previous } : item,
          ),
        )
        notify(readMessage(error, '重命名失败'))
      }
    },
    [notify],
  )

  const togglePin = useCallback(
    async (thread: ThreadSummary, pinned: boolean) => {
      setThreads(list =>
        sortThreads(
          list.map(item => (item.thread_id === thread.thread_id ? { ...item, pinned } : item)),
        ),
      )
      try {
        await pinThread(thread.thread_id, pinned)
      } catch (error) {
        setThreads(list =>
          sortThreads(
            list.map(item =>
              item.thread_id === thread.thread_id ? { ...item, pinned: thread.pinned } : item,
            ),
          ),
        )
        notify(readMessage(error, '置顶状态没能更新'))
      }
    },
    [notify],
  )

  const remove = useCallback(
    async (thread: ThreadSummary) => {
      try {
        await deleteThread(thread.thread_id)
        setThreads(list => list.filter(item => item.thread_id !== thread.thread_id))
        if (activeRef.current === thread.thread_id) startNew()
        notify('会话已删除')
      } catch (error) {
        notify(readMessage(error, '删除失败'))
      }
    },
    [notify, startNew],
  )

  const copy = useCallback(
    async (text: string) => {
      const ok = await copyText(text)
      notify(ok ? '已复制' : '复制失败，请手动选择文本')
    },
    [notify],
  )

  // 首页带来的问题只写入新对话草稿；移除 URL 参数，发送由用户决定。
  useEffect(() => {
    if (route.path !== '/chat') return
    const ask = route.query.get('ask')
    if (!ask) return
    initialDraft.current = ask
    startNew()
    setDraft(ask)
    replaceQuery('/chat', new URLSearchParams())
  }, [route.path, route.query, startNew, setDraft])

  // 首次进入：带问题时停留在草稿新对话，否则接上上次那段会话。
  useEffect(() => {
    if (!lastThreadKey) return
    let cancelled = false
    void (async () => {
      const list = await refreshThreads()
      if (cancelled) return
      booted.current = true

      const first = initialDraft.current
      if (first) {
        initialDraft.current = null
        return
      }

      const saved = localStorage.getItem(lastThreadKey)
      if (saved && list.some(thread => thread.thread_id === saved)) {
        void openThread(saved)
      }
    })()

    return () => {
      cancelled = true
      abortRef.current?.abort()
    }
  }, [openThread, refreshThreads, lastThreadKey])

  // 搜索会话标题（防抖），关键词清空时回到全部
  useEffect(() => {
    if (!booted.current) return
    const query = keyword.trim()
    const timer = window.setTimeout(() => {
      setThreadsState('loading')
      fetchThreads(query)
        .then(list => {
          if (keywordRef.current.trim() !== query) return
          setThreads(list)
          setThreadsState('ready')
          setThreadsError(null)
        })
        .catch(error => {
          setThreadsState('error')
          setThreadsError(readMessage(error, '搜索失败'))
        })
    }, 240)
    return () => window.clearTimeout(timer)
  }, [fetchThreads, keyword])

  useEffect(() => () => {
    if (toastTimer.current) window.clearTimeout(toastTimer.current)
  }, [])

  useEffect(() => {
    localStorage.setItem(SIDE_OPEN, sideOpen ? '1' : '0')
  }, [sideOpen])

  const activeThread = threads.find(thread => thread.thread_id === activeId)
  const title =
    activeThread?.title?.trim() ||
    (messages[0]?.role === 'user' ? messages[0].text.slice(0, 20) : tr('新对话', '新對話', 'New chat'))

  return (
    <div className="ws" data-side={sideOpen ? 'open' : 'closed'}>
      <ChatSidebar
        account={account}
        threads={threads}
        state={threadsState}
        error={threadsError}
        activeId={activeId}
        keyword={keyword}
        open={sidebarOpen}
        sideOpen={sideOpen}
        onKeyword={setKeyword}
        onSelect={thread => void openThread(thread.thread_id)}
        onNew={startNew}
        onReload={() => void refreshThreads()}
        onPin={(thread, pinned) => void togglePin(thread, pinned)}
        onRename={(thread, next) => void rename(thread, next)}
        onDelete={thread => void remove(thread)}
        onClose={() => setSidebarOpen(false)}
        onLogout={async () => {
          try { await onLogout() } catch (error) { notify(accountError(error, tr)) }
        }}
        onToggleSide={() => setSideOpen(open => !open)}
      />

      {sidebarOpen && (
        <button
          className="ws-scrim"
          type="button"
          aria-label={tr('收起会话列表', '收起對話清單', 'Close chat list')}
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <ChatThread
        needsApiKey={Boolean(account && !hasApiKey)}
        onSignIn={account ? undefined : requestSignIn}
        title={title}
        modelSettings={modelSettings}
        onModelSettings={setModelSettings}
        contextUsage={[...messages].reverse().find(message => message.runtime?.contextUsage)?.runtime?.contextUsage}
        draft={draft}
        onDraftChange={text => {
          if (account && text.length > LONG_TEXT) {
            if (attachmentDraft.addFiles([textFile(text)])) { setDraft(''); notify('长文本已转为附件，可点击卡片查看和编辑') }
            else setDraft(text)
          } else setDraft(text)
        }}
        attachmentDrafts={attachmentDraft.items}
        attachmentsReady={attachmentDraft.ready}
        onFiles={files => { if (account) attachmentDraft.addFiles(files); else requestSignIn() }}
        onRemoveAttachment={attachmentDraft.remove}
        onReplaceAttachment={(key, file) => { attachmentDraft.remove(key); attachmentDraft.addFiles([file]) }}
        onAttachmentError={notify}
        messages={messages}
        versions={versions}
        busy={busy}
        locked={switching}
        note={note}
        historyState={historyState}
        historyError={historyError}
        hasMore={hasMore}
        loadingMore={loadingMore}
        seeds={sampleQuestions}
        onSend={ask}
        onStop={stop}
        onRetryHistory={() => activeId && void openThread(activeId)}
        onLoadMore={loadMore}
        onRegenerate={target => void regenerate(target)}
        onEdit={(target, text) => void editMessage(target, text)}
        onSwitchVersion={(target, branchNum) => void switchTo(target, branchNum)}
        onCopy={text => void copy(text)}
        onOpenSidebar={() => setSidebarOpen(true)}
        onToggleSide={() => setSideOpen(open => !open)}
      />

      {toast && (
        <div className="ws-toast" role="status">
          {toast}
        </div>
      )}
    </div>
  )
}

function sortThreads(list: ThreadSummary[]): ThreadSummary[] {
  return [...list].sort((a, b) => {
    if (a.pinned !== b.pinned) return a.pinned ? -1 : 1
    return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime()
  })
}

function readMessage(error: unknown, fallback: string): string {
  if (error instanceof ChatError) return error.message
  if (error instanceof Error && error.message) return error.message
  return fallback
}
