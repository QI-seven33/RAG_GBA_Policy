import { useId, useState } from 'react'
import type { ChatSource, EvidenceStatus } from '../lib/chat'
import { useUi } from '../lib/uiLanguage'

const PREVIEW = 3

type Group = {
  key: string
  title: string
  href: string
  meta: string
  quote: string
  sections: string[]
}

/**
 * 政策依据。RAG 的价值一半在答案、一半在「答案是从哪句话里读出来的」，
 * 所以来源不折进正文，单独一块列在后面。
 *
 * 同一份文件的多个条款按文件合并，标题只出现一次，条款列在下面——
 * 否则检索命中三个片段就会把同一个文件名重复印三遍。
 *
 * 样式做成一行行外链：链接图标 + 文件名 + 一行章节。它指向的是原文，
 * 所以给的是链接图标和蓝色，而不是一叠文件袋。
 */
export function SourceList({
  sources,
  evidence,
}: {
  sources: ChatSource[]
  evidence: EvidenceStatus | null
}) {
  const { tr } = useUi()
  const [expanded, setExpanded] = useState(false)
  const listId = useId()

  const groups = groupSources(sources)

  if (!groups.length) {
    return evidence === 'empty' ? (
      <p className="refs-empty">{tr('这一轮没有检索到参考来源，请结合原始资料核对回答。', '這一輪沒有檢索到參考來源，請查閱原始資料核對回答。', 'No sources were retrieved for this answer.')}</p>
    ) : null
  }

  const visible = expanded ? groups : groups.slice(0, PREVIEW)
  const rest = groups.length - PREVIEW

  return (
    <div className="refs">
      {/* 原“政策依据”专用于政策检索；改成中性文案，也适合天气等联网查询。 */}
      <p className="refs-label">{tr('参考来源', '參考來源', 'Sources')}</p>

      <ol className="refs-list" id={listId}>
        {visible.map(group => (
          <li className="ref" key={group.key} data-link={Boolean(group.href)}>
            {/* 有地址才给图标；没有地址的来源留一个同宽的位，标题仍然对齐 */}
            <span className="ref-icon" aria-hidden="true">
              {group.href && <SiteIcon href={group.href} />}
            </span>
            <div className="ref-body">
              {group.href ? (
                <a className="ref-title" href={group.href} target="_blank" rel="noreferrer noopener">
                  {group.title}
                </a>
              ) : (
                <span className="ref-title">{group.title}</span>
              )}
              <p className="ref-meta">
                {group.quote ? (
                  <span className="ref-quote" title={group.quote}>
                    {group.quote}
                  </span>
                ) : (
                  group.meta
                )}
              </p>
            </div>
          </li>
        ))}
      </ol>

      {rest > 0 && (
        <button
          className="refs-more"
          type="button"
          aria-expanded={expanded}
          aria-controls={listId}
          onClick={() => setExpanded(value => !value)}
        >
          {expanded ? tr('收起文件', '收起文件', 'Show fewer sources') : tr(`还有 ${rest} 份文件`, `還有 ${rest} 份文件`, `Show ${rest} more`) }
          <IconChevron />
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
      quote: showSection ? section : '',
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

const ICON = {
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.6,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
} as const

/**
 * 网站图标。优先取该站自己的 /favicon.ico（官网站点基本都有），
 * 拿不到再退到公共图标服务，最后退回通用链接图标——
 * 任何一个环节失败都不能把一行来源变成破图。
 */
function SiteIcon({ href }: { href: string }) {
  const [stage, setStage] = useState(0)
  const host = (() => {
    try { return new URL(href).host } catch { return '' }
  })()
  if (!host || stage > 1) return <IconLink />
  const src = stage === 0 ? `${new URL(href).origin}/favicon.ico` : `https://favicon.im/${host}?larger=true`
  return (
    <img
      className="ref-favicon"
      src={src}
      alt=""
      width={16}
      height={16}
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setStage(value => value + 1)}
    />
  )
}

function IconLink() {
  return (
    <svg viewBox="0 0 24 24" width="14" height="14" {...ICON} aria-hidden="true">
      <path d="M10.6 13.4a4.2 4.2 0 0 0 6 0l2.6-2.6a4.2 4.2 0 0 0-6-6l-1 1" />
      <path d="M13.4 10.6a4.2 4.2 0 0 0-6 0l-2.6 2.6a4.2 4.2 0 0 0 6 6l1-1" />
    </svg>
  )
}

/** 展开更多依据：一个向下的折角，比给整行铺一块灰底安静 */
function IconChevron() {
  return (
    <svg viewBox="0 0 24 24" width="13" height="13" {...ICON} aria-hidden="true">
      <path d="m6 9.5 6 6 6-6" />
    </svg>
  )
}
