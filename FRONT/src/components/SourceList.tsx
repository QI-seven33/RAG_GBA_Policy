import { useState } from 'react'
import type { ChatSource, EvidenceStatus } from '../lib/chat'

const PREVIEW = 3

type Group = {
  key: string
  title: string
  href: string
  meta: string
  sections: string[]
}

/**
 * 政策依据。RAG 的价值一半在答案、一半在「答案是从哪句话里读出来的」，
 * 所以来源不折进正文，单独一块列在后面。
 *
 * 同一份文件的多个条款按文件合并，标题只出现一次，条款列在下面——
 * 否则检索命中三个片段就会把同一个文件名重复印三遍。
 */
export function SourceList({
  sources,
  evidence,
}: {
  sources: ChatSource[]
  evidence: EvidenceStatus | null
}) {
  const [expanded, setExpanded] = useState(false)

  const groups = groupSources(sources)

  if (!groups.length) {
    return evidence === 'empty' ? (
      <p className="refs-empty">这一轮没有检索到政策原文，回答缺少可核对的依据。</p>
    ) : null
  }

  const visible = expanded ? groups : groups.slice(0, PREVIEW)
  const rest = groups.length - visible.length

  return (
    <div className="refs">
      <div className="refs-head">
        <span className="label">依据 · Sources</span>
        <span className="refs-count num">{groups.length}</span>
      </div>

      <ol className="refs-list">
        {visible.map((group, index) => (
          <li className="ref" key={group.key}>
            <span className="ref-index num">{String(index + 1).padStart(2, '0')}</span>
            <div className="ref-body">
              {group.href ? (
                <a className="ref-title" href={group.href} target="_blank" rel="noreferrer noopener">
                  {group.title}
                </a>
              ) : (
                <span className="ref-title">{group.title}</span>
              )}
              {group.meta && <p className="ref-meta">{group.meta}</p>}
              {group.sections.map(section => (
                <p className="ref-section" key={section}>
                  {section}
                </p>
              ))}
            </div>
          </li>
        ))}
      </ol>

      {rest > 0 && (
        <button className="refs-more" type="button" onClick={() => setExpanded(true)}>
          还有 {rest} 份文件
        </button>
      )}
    </div>
  )
}

/** 先按 chunk 去重，再按「文件」合并条款。 */
function groupSources(sources: ChatSource[]): Group[] {
  const seen = new Set<string>()
  const groups = new Map<string, Group>()

  for (const source of sources) {
    const chunkKey = source.chunk_id || `${source.title ?? ''}::${source.section_title ?? ''}`
    if (seen.has(chunkKey)) continue
    seen.add(chunkKey)

    const href = httpUrl(source.source_url || source.url || '')
    const title = source.title?.trim() || fileName(href || source.source_url || source.url || '')
    const fileKey = `${title}::${href}::${source.policy_no ?? ''}`

    // 切块时没识别到章节的片段，section_title 会退化成「片段 10」，对读者没有意义
    const section = source.section_title?.trim()
    const showSection = section && !/^片段\s*\d+$/.test(section)

    const group = groups.get(fileKey)
    if (group) {
      if (showSection && !group.sections.includes(section)) group.sections.push(section)
      continue
    }

    groups.set(fileKey, {
      key: fileKey,
      title,
      href,
      meta: [source.city, source.policy_no, source.status].filter(Boolean).join(' · '),
      sections: showSection ? [section] : [],
    })
  }

  return [...groups.values()]
}

/** 只有真正的 http(s) 地址才做成外链；库里不少来源是文件名，点开只会 404。 */
function httpUrl(url: string): string {
  return /^https?:\/\//i.test(url.trim()) ? url.trim() : ''
}

function fileName(path: string): string {
  const name = path.split(/[\\/]/).pop() ?? ''
  return name.replace(/\.(txt|md|pdf|docx?)$/i, '') || '未命名文件'
}
