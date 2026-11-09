import type { ChatSource, EvidenceStatus, HistoryMessage, VersionEntry } from './chat'

export type Phase = 'done' | 'streaming' | 'stopped' | 'error'

/**
 * 视图里的消息。服务端只给纯文本与来源，阶段、错误、编辑态都是前端临时状态。
 * messageId 只在服务端消息上存在——流式期间是 null，流结束后用历史同步补回来。
 */
export type Msg = {
  key: string
  messageId: string | null
  versionGroupId: string | null
  versionNum: number
  role: 'user' | 'assistant'
  text: string
  sources: ChatSource[]
  evidence: EvidenceStatus | null
  phase: Phase
  error?: string
  createdAt: number | null
}

export function fromHistory(message: HistoryMessage, index: number): Msg {
  return {
    key: message.messageId || `history-${index}-${message.createdAt ?? 0}`,
    messageId: message.messageId,
    versionGroupId: message.versionGroupId,
    versionNum: message.versionNum ?? 0,
    role: message.role,
    text: message.text,
    sources: message.sources ?? [],
    evidence: message.evidenceStatus ?? null,
    phase: 'done',
    createdAt: message.createdAt,
  }
}

/** 某个版本组的全部分支，按 branch_num 升序。 */
export function versionsOf(
  versions: Record<string, VersionEntry[]>,
  groupId: string | null,
): VersionEntry[] {
  if (!groupId) return []
  const list = versions[groupId]
  if (!list?.length) return []
  return [...list].sort((a, b) => a.branch_num - b.branch_num)
}

/** 当前消息在版本组里的位置，找不到返回 -1。 */
export function versionIndex(list: VersionEntry[], num: number): number {
  return list.findIndex(entry => entry.branch_num === num)
}
