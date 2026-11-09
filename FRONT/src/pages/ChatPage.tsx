import { useCallback, useEffect, useRef, useState } from 'react'
import { AppHeader } from '../components/AppHeader'
import { ChatSidebar } from '../components/ChatSidebar'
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
  type EvidenceStatus,
  type HistoryMessage,
  type ThreadSummary,
  type VersionArgs,
  type VersionEntry,
} from '../lib/chat'
import { fromHistory, type Msg } from '../lib/messages'
import { copyText, listTime } from '../lib/format'
import { replaceQuery, useRoute } from '../lib/router'
import { sampleQuestions } from '../content'
import '../styles/home.css'
import '../styles/app.css'

const PAGE = 30
const LAST_THREAD = 'gba:last-thread'

type TurnArgs = {
  query: string
  /** 这一轮之前保留的消息 */
  base: Msg[]
  /** 新提问气泡；重新生成时传 null */
  userText: string | null
  version?: VersionArgs
}

/**
 * 对话工作区。
 *
 * 一条提问的生命周期：先在本地插入气泡与占位回答 → 收 SSE 事件增量渲染 →
 * 结束后用 /api/chat/history 回读一次，把服务端的 messageId / 版本组补到本地。
 * 编辑重发和重新生成会先分叉（后端换 active leaf），再走同一条流式路径。
 */
export function ChatPage() {
  const route = useRoute()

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

  const activeRef = useRef<string | null>(null)
  const busyRef = useRef(false)
  const abortRef = useRef<AbortController | null>(null)
  const cursor = useRef<number | null>(null)
  const gen = useRef(0)
  const booted = useRef(false)
  const keywordRef = useRef('')
  const initialAsk = useRef<string | null>(null)
  const toastTimer = useRef<number | null>(null)

  keywordRef.current = keyword

  const notify = useCallback((text: string) => {
    setToast(text)
    if (toastTimer.current) window.clearTimeout(toastTimer.current)
    toastTimer.current = window.setTimeout(() => setToast(null), 2600)
  }, [])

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
        for (let i = 0; i < server.length; i += 1) {
          if (used.has(i)) continue
          const candidate = server[i]
          if (candidate.role !== item.role) continue
          const same =
            candidate.text === item.text ||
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
        return {
          ...item,
          key: source.messageId ?? item.key,
          messageId: source.messageId,
          versionGroupId: source.versionGroupId,
          versionNum: source.versionNum,
          sources: item.sources.length ? item.sources : (source.sources ?? []),
          evidence: item.evidence ?? source.evidenceStatus ?? null,
          createdAt: source.createdAt ?? item.createdAt,
        }
      })

      if (!markStopped) return next
      const last = next.length - 1
      if (last < 0 || next[last].role !== 'assistant') return next
      return next.map((item, index) =>
        index === last ? { ...item, phase: 'stopped' as const } : item,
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
      if (busyRef.current) {
        abortRef.current?.abort()
        void stopChat(activeRef.current ?? threadId)
      }
      activeRef.current = threadId
      setActiveId(threadId)
      localStorage.setItem(LAST_THREAD, threadId)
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
    [],
  )

  const startNew = useCallback(() => {
    if (busyRef.current) {
      abortRef.current?.abort()
      void stopChat(activeRef.current ?? '')
    }
    gen.current += 1
    activeRef.current = null
    setActiveId(null)
    setMessages([])
    setVersions({})
    setHistoryState('idle')
    setHistoryError(null)
    setHasMore(false)
    setLoadingMore(false)
    setNote(null)
    cursor.current = null
    localStorage.removeItem(LAST_THREAD)
    setSidebarOpen(false)
  }, [])

  const stop = useCallback(() => {
    const id = activeRef.current
    abortRef.current?.abort()
    if (id) void stopChat(id)
  }, [])

  const runTurn = useCallback(
    async ({ query, base, userText, version }: TurnArgs) => {
      if (busyRef.current) return

      const threadId = activeRef.current ?? newThreadId()
      const fresh = activeRef.current === null
      activeRef.current = threadId
      setActiveId(threadId)
      localStorage.setItem(LAST_THREAD, threadId)

      const token = gen.current + 1
      gen.current = token

      const answerKey = `local-a-${token}`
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
        createdAt: null,
      }
      const question: Msg | null = userText
        ? {
            key: `local-q-${token}`,
            messageId: null,
            versionGroupId: null,
            versionNum: 0,
            role: 'user',
            text: userText,
            sources: [],
            evidence: null,
            phase: 'done',
            createdAt: Date.now(),
          }
        : null

      setMessages([...base, ...(question ? [question] : []), answer])
      setBusy(true)
      busyRef.current = true
      setNote('正在理解问题')
      setHistoryState('ready')

      if (fresh) {
        const now = new Date().toISOString()
        setThreads(list => [
          {
            thread_id: threadId,
            workspace_id: 'default_chat',
            title: query.slice(0, 30),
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
          signal: controller.signal,
          onEvent: event => {
            if (event.type === 'text') {
              received += event.content
              setNote(null)
              setMessages(list =>
                list.map(item =>
                  item.key === answerKey ? { ...item, text: item.text + event.content } : item,
                ),
              )
            } else if (event.type === 'tool_call') {
              setNote('正在检索政策原文')
            } else if (event.type === 'tool_result') {
              sources = event.sources
              evidence = event.evidence
              if (event.sources.length) {
                setNote(`已找到 ${event.sources.length} 条政策依据，正在作答`)
              }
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
                    error:
                      '这一轮没有生成正文，检索到的依据仍列在下面。可以重新生成，或把问题拆得更具体一些。',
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
                ? { ...item, phase: 'done', sources, evidence }
                : item,
            ),
          )
        }
      } catch (error) {
        if (isAbortError(error)) {
          stopped = true
          setMessages(list =>
            list.map(item =>
              item.key === answerKey ? { ...item, phase: 'stopped', sources, evidence } : item,
            ),
          )
        } else {
          setMessages(list =>
            list.map(item =>
              item.key === answerKey
                ? {
                    ...item,
                    phase: 'error',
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
    [settle],
  )

  const ask = useCallback(
    (text: string) => {
      const query = text.trim()
      if (!query) return
      void runTurn({ query, base: messages, userText: query })
    },
    [messages, runTurn],
  )

  const regenerate = useCallback(
    async (target: Msg) => {
      const threadId = activeRef.current
      if (!threadId || !target.messageId || busyRef.current) return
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
    [messages, notify, runTurn],
  )

  const editMessage = useCallback(
    async (target: Msg, text: string) => {
      const threadId = activeRef.current
      if (!threadId || !target.messageId || busyRef.current) return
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
    [messages, notify, runTurn],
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

  // 地址里的 ?ask= 只消费一次，然后从 URL 上抹掉，避免后退或分享链接时重复提问
  useEffect(() => {
    const ask = route.query.get('ask')
    if (!ask) return
    initialAsk.current = ask
    replaceQuery('/chat', new URLSearchParams())
  }, [route.query])

  // 首次进入：读会话列表；带问题就直接开始，否则接上上次那段会话
  useEffect(() => {
    let cancelled = false
    void (async () => {
      const list = await refreshThreads()
      if (cancelled) return
      booted.current = true

      const first = initialAsk.current
      if (first) {
        initialAsk.current = null
        void runTurn({ query: first, base: [], userText: first })
        return
      }

      const saved = localStorage.getItem(LAST_THREAD)
      if (saved && list.some(thread => thread.thread_id === saved)) {
        void openThread(saved)
      }
    })()

    return () => {
      cancelled = true
      abortRef.current?.abort()
    }
  }, [openThread, refreshThreads, runTurn])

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

  useEffect(() => {
    document.body.dataset.page = 'chat'
    return () => {
      delete document.body.dataset.page
      if (toastTimer.current) window.clearTimeout(toastTimer.current)
    }
  }, [])

  const activeThread = threads.find(thread => thread.thread_id === activeId)
  const turns = messages.filter(item => item.role === 'user').length
  const title =
    activeThread?.title?.trim() ||
    (messages[0]?.role === 'user' ? messages[0].text.slice(0, 20) : '新对话')
  const meta = activeId
    ? `${turns} 轮问答 · ${listTime(activeThread?.updated_at) || '刚刚更新'}`
    : '还没有开始，问一句试试'

  return (
    <div className="ws">
      <AppHeader />

      <div className="ws-body">
        <ChatSidebar
          threads={threads}
          state={threadsState}
          error={threadsError}
          activeId={activeId}
          keyword={keyword}
          open={sidebarOpen}
          onKeyword={setKeyword}
          onSelect={thread => void openThread(thread.thread_id)}
          onNew={startNew}
          onReload={() => void refreshThreads()}
          onPin={(thread, pinned) => void togglePin(thread, pinned)}
          onRename={(thread, next) => void rename(thread, next)}
          onDelete={thread => void remove(thread)}
          onClose={() => setSidebarOpen(false)}
        />

        {sidebarOpen && <button className="ws-scrim" type="button" aria-label="收起会话列表" onClick={() => setSidebarOpen(false)} />}

        <ChatThread
          title={title}
          meta={meta}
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
          onNew={startNew}
          onRetryHistory={() => activeId && void openThread(activeId)}
          onLoadMore={loadMore}
          onRegenerate={target => void regenerate(target)}
          onEdit={(target, text) => void editMessage(target, text)}
          onSwitchVersion={(target, branchNum) => void switchTo(target, branchNum)}
          onCopy={text => void copy(text)}
          onOpenSidebar={() => setSidebarOpen(true)}
        />
      </div>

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
