import { useEffect, useId, useMemo, useRef, useState } from 'react'
import type { CSSProperties, RefObject } from 'react'
import type { Msg } from '../lib/messages'
import { stampTime } from '../lib/format'

/** 沿用 Umi 的历史刻度、邻近展开与预览动画；导航只滚动已加载的消息，不改变会话。 */
export function ConversationMap({ messages, canvasRef }: {
  messages: Msg[]
  canvasRef: RefObject<HTMLDivElement>
}) {
  const turns = useMemo(() => messages.filter(message => message.role === 'user'), [messages])
  const [activeId, setActiveId] = useState<string | null>(null)
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const [previewId, setPreviewId] = useState<string | null>(null)
  const [previewY, setPreviewY] = useState(0)
  const railRef = useRef<HTMLElement>(null)
  const ticksRef = useRef<HTMLDivElement>(null)
  const previewTooltipId = useId()

  useEffect(() => {
    const root = canvasRef.current
    if (!root || !turns.length) return
    let frame = 0
    const refresh = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        const edge = root.getBoundingClientRect().top + 90
        let current = turns[0].key
        for (const turn of turns) {
          const element = document.getElementById(`msg-${turn.key}`)
          if (element && element.getBoundingClientRect().top <= edge) current = turn.key
        }
        setActiveId(current)
      })
    }
    refresh()
    root.addEventListener('scroll', refresh, { passive: true })
    return () => {
      root.removeEventListener('scroll', refresh)
      cancelAnimationFrame(frame)
    }
  }, [canvasRef, turns])

  useEffect(() => {
    const ticks = ticksRef.current
    const current = ticks?.querySelector<HTMLButtonElement>('button.active')
    // 仅滚动刻度自身；不能用 scrollIntoView 连带拖动消息区。
    if (ticks && current && !ticks.matches(':hover') && !ticks.contains(document.activeElement)) {
      const top = current.offsetTop - ticks.offsetTop
      if (top < ticks.scrollTop) ticks.scrollTop = top
      else if (top + current.offsetHeight > ticks.scrollTop + ticks.clientHeight) {
        ticks.scrollTop = top + current.offsetHeight - ticks.clientHeight
      }
    }
  }, [activeId])

  if (!turns.length) return null
  const hoveredIndex = turns.findIndex(turn => turn.key === hoveredId)
  const previewIndex = messages.findIndex(message => message.key === previewId)
  const preview = messages[previewIndex]
  const answer = previewIndex >= 0 && messages[previewIndex + 1]?.role === 'assistant'
    ? messages[previewIndex + 1] : undefined
  const previewVisible = Boolean(hoveredId && preview)

  const showPreview = (id: string, button: HTMLButtonElement) => {
    const rail = railRef.current
    if (!rail) return
    const bounds = rail.getBoundingClientRect()
    const center = button.getBoundingClientRect().top - bounds.top + button.offsetHeight / 2
    setPreviewY(Math.max(58, Math.min(Math.max(58, bounds.height - 58), center)))
    setHoveredId(id)
    setPreviewId(id)
  }

  return (
    <nav ref={railRef} className="conversation-map" aria-label="历史消息时间线"
      onMouseLeave={() => setHoveredId(null)}>
      <div ref={ticksRef} className="conversation-map-ticks">
        {turns.map((turn, index) => {
          const distance = hoveredIndex < 0 ? Infinity : Math.abs(index - hoveredIndex)
          const width = distance < 5 ? 10 + 21 * Math.exp(-distance * 0.55) : 9
          return (
            <button key={turn.key} type="button" className={turn.key === activeId ? 'active' : ''}
              aria-label={`跳转到第 ${index + 1} 轮 ${stampTime(turn.createdAt)}`}
              aria-current={turn.key === activeId ? 'location' : undefined}
              aria-describedby={hoveredId === turn.key ? previewTooltipId : undefined}
              style={{ '--tick-width': `${width}px` } as CSSProperties}
              onMouseEnter={event => showPreview(turn.key, event.currentTarget)}
              onFocus={event => showPreview(turn.key, event.currentTarget)}
              onBlur={() => setHoveredId(null)}
              onClick={() => {
                const root = canvasRef.current
                const element = document.getElementById(`msg-${turn.key}`)
                if (root && element) root.scrollTo({
                  top: root.scrollTop + element.getBoundingClientRect().top
                    - root.getBoundingClientRect().top - 24,
                  behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
                })
              }}><span /></button>
          )
        })}
      </div>
      <div id={previewTooltipId}
        className={`conversation-map-preview ${previewVisible ? 'is-visible' : ''}`}
        role="tooltip" aria-hidden={!previewVisible}
        style={{ '--preview-y': `${previewY}px` } as CSSProperties}>
        {preview && <>
          <strong>{preview.text.trim() || '空白消息'}</strong>
          {answer?.text && <p>{answer.text}</p>}
          <time dateTime={preview.createdAt ? new Date(preview.createdAt).toISOString() : undefined}>
            {stampTime(preview.createdAt) || '时间未记录'}
          </time>
        </>}
      </div>
    </nav>
  )
}
