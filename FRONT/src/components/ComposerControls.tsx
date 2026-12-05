import { useEffect, useId, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import type { ContextUsage, ModelSettings } from '../lib/chat'
import { useUi } from '../lib/uiLanguage'

/**
 * 模型与思考强度合成一个菜单。
 *
 * 挡位不是自拟的：DeepSeek 的 reasoning_effort 取值就是 none / low / high / max
 * （none 即关闭思考），不传时默认 high。界面上四个选项与之逐一对应，
 * 值仍用 off/low/high/max，后端 model_options 直接映射到 thinking 与 reasoning_effort。
 */
export const CHAT_MODELS = [
  {
    id: 'deepseek-flash',
    name: 'DeepSeek-V4.1-Flash',
    short: 'V4.1-Flash',
    desc: '快速对话，日常问答',
  },
  {
    id: 'deepseek-v4-pro',
    name: 'DeepSeek-V4-Pro',
    short: 'V4-Pro',
    desc: '复杂任务与专业文本，推理更强',
  },
] as const

export const THINKING_LEVELS = [
  { value: 'off', label: '关闭', desc: '非思考模式，响应最快' },
  { value: 'low', label: '低', desc: '思考较短，适合简单核对' },
  { value: 'high', label: '高', desc: '速度与深度均衡的默认档' },
  { value: 'max', label: '最高', desc: '思考最充分，也最慢' },
] as const

const SETTINGS_KEY = 'gba:model-settings:v2'
/** 退场动画时长，和 CSS 里的 .composer-pop 淡出保持一致；到点才真正卸载节点。 */
const CLOSE_MS = 130

/** 由页面统一持久化，读写用同一个键，避免改了键名之后设置存不进去。 */
export function saveModelSettings(settings: ModelSettings) {
  try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings)) } catch { /* 隐私模式下写不进去，忽略 */ }
}

export function readModelSettings(): ModelSettings {
  try {
    const saved = JSON.parse(localStorage.getItem(SETTINGS_KEY) ?? '{}')
    return {
      model: CHAT_MODELS.some(m => m.id === saved.model) ? saved.model : 'deepseek-flash',
      // 默认 high 与接口默认一致，也让思考过程开箱可见
      thinking: THINKING_LEVELS.some(level => level.value === saved.thinking) ? saved.thinking : 'high',
    }
  } catch {
    return { model: 'deepseek-flash', thinking: 'high' }
  }
}

const tokens = (value: number) => value >= 1_000_000 ? `${(value / 1_000_000).toFixed(1)}M`
  : value >= 1000 ? `${(value / 1000).toFixed(1)}K` : `${value}`

/**
 * 浮层的进退场：关掉之后先挂 130ms 播放淡出，再卸载。
 * 只做入场的话关闭是硬切，菜单消失得很突兀。
 */
function usePresence(open: boolean) {
  const [mounted, setMounted] = useState(open)
  const [closing, setClosing] = useState(false)

  useEffect(() => {
    if (open) {
      setMounted(true)
      setClosing(false)
      return
    }
    if (!mounted) return
    setClosing(true)
    const timer = window.setTimeout(() => {
      setMounted(false)
      setClosing(false)
    }, CLOSE_MS)
    return () => window.clearTimeout(timer)
  }, [open, mounted])

  return { mounted, closing }
}

/** 点外面或按 Esc 关掉浮层；浮层开着时才挂监听。 */
function useDismiss(open: boolean, close: () => void) {
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onDown = (event: MouseEvent) => {
      if (root.current && !root.current.contains(event.target as Node)) close()
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close()
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open, close])
  return root
}

export function ComposerControls({ settings, onChange, usage, disabled }: {
  settings: ModelSettings; onChange: (next: ModelSettings) => void; usage?: ContextUsage; disabled: boolean
}) {
  const { tr } = useUi()
  const menuId = useId()
  const usageId = useId()
  const [menuOpen, setMenuOpen] = useState(false)
  const [usageOpen, setUsageOpen] = useState(false)

  useEffect(() => { if (disabled) setMenuOpen(false) }, [disabled])

  const closeMenu = useRef(() => setMenuOpen(false)).current
  const closeUsage = useRef(() => setUsageOpen(false)).current
  const menuRoot = useDismiss(menuOpen, closeMenu)
  const usageRoot = useDismiss(usageOpen, closeUsage)

  const menu = usePresence(menuOpen)
  const usageLayer = usePresence(usageOpen)

  const model = CHAT_MODELS.find(item => item.id === settings.model) ?? CHAT_MODELS[0]
  const level = THINKING_LEVELS.find(item => item.value === settings.thinking) ?? THINKING_LEVELS[0]
  const levelIndex = Math.max(0, THINKING_LEVELS.findIndex(item => item.value === settings.thinking))
  const percent = usage ? usage.usedTokens / usage.limitTokens * 100 : 0
  const limit = usage?.limitTokens ?? 1_000_000
  const usageLabel = tr('上下文用量', '上下文用量', 'Context usage')
  const thinkingLabel = tr('思考强度', '思考強度', 'Reasoning effort')
  const levels = [tr('关闭', '關閉', 'Off'), tr('低', '低', 'Low'), tr('高', '高', 'High'), tr('最高', '最高', 'Max')]

  return <div className="composer-options">
    <div className="composer-pop-root" ref={usageRoot}>
      <button
        className="composer-context"
        type="button"
        aria-expanded={usageOpen}
        aria-controls={usageId}
        aria-label={usage
          ? `上下文已使用 ${percent.toFixed(1)}%，${tokens(usage.usedTokens)} / ${tokens(limit)}`
          : usageLabel}
        onClick={() => setUsageOpen(value => !value)}
      >
        <svg width="15" height="15" viewBox="0 0 24 24" aria-hidden="true">
          <circle className="context-track" cx="12" cy="12" r="9" />
          <circle className="context-value" cx="12" cy="12" r="9" pathLength="100"
            strokeDasharray={`${Math.min(100, Math.max(0, percent))} 100`} />
        </svg>
        <span>{usage ? `${percent.toFixed(1)}%` : tr('用量', '用量', 'Usage')}</span>
      </button>

      {usageLayer.mounted && <div
        className="composer-pop composer-usage-pop"
        id={usageId}
        role="dialog"
        aria-label={usageLabel}
        data-closing={usageLayer.closing || undefined}
      >
        <p className="composer-pop-title">{usageLabel}</p>
        {usage ? (
          <>
            <p className="composer-usage-value">{percent.toFixed(1)}<small>%</small></p>
            <div className="composer-usage-bar" aria-hidden="true">
              <i style={{ width: `${Math.min(100, Math.max(0, percent))}%` }} />
            </div>
            <dl className="composer-usage-rows">
              <div><dt>{tr('已用', '已用', 'Used')}</dt><dd>{tokens(usage.usedTokens)}</dd></div>
              <div><dt>{tr('上限', '上限', 'Limit')}</dt><dd>{tokens(limit)}</dd></div>
              <div><dt>{tr('本轮输入', '本輪輸入', 'Input')}</dt><dd>{tokens(usage.inputTokens)}</dd></div>
              <div><dt>{tr('本轮输出', '本輪輸出', 'Output')}</dt><dd>{tokens(usage.outputTokens)}</dd></div>
            </dl>
            <p className="composer-pop-note">
              API 实际用量 · {CHAT_MODELS.find(item => item.id === usage.model)?.name ?? usage.model}
            </p>
          </>
        ) : (
          <>
            <p className="composer-usage-empty">发送一轮后，这里显示本轮调用的实际用量。</p>
            <dl className="composer-usage-rows">
              <div><dt>上下文上限</dt><dd>{tokens(limit)}</dd></div>
            </dl>
          </>
        )}
      </div>}
    </div>

    <div className="composer-pop-root" ref={menuRoot}>
      <button
        className="composer-model-trigger"
        type="button"
        aria-haspopup="menu"
        aria-expanded={menuOpen}
        aria-controls={menuId}
        disabled={disabled}
        onClick={() => setMenuOpen(value => !value)}
      >
        {/* 窄屏放不下全名，用短名顶上，桌面一律显示完整模型名 */}
        <span className="composer-model-full">{model.name}</span>
        <span className="composer-model-short">{model.short}</span>
        {settings.thinking !== 'off' && <span className="composer-trigger-level">{tr('思考', '思考', 'Reasoning')} · {levels[levelIndex]}</span>}
        <svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="m4 6 4 4 4-4" /></svg>
      </button>

      {menu.mounted && <div
        className="composer-pop composer-menu"
        id={menuId}
        role="menu"
        aria-label={tr('模型与思考强度', '模型與思考強度', 'Model and reasoning effort')}
        data-closing={menu.closing || undefined}
      >
        <p className="composer-pop-title">{tr('模型', '模型', 'Model')}</p>
        {CHAT_MODELS.map(item => (
          <button
            className="composer-menu-row"
            key={item.id}
            type="button"
            role="menuitemradio"
            aria-checked={settings.model === item.id}
            onClick={() => onChange({ ...settings, model: item.id })}
          >
            <span className="composer-menu-main">
              <span>{item.name}</span>
              <span className="composer-menu-desc">{item.desc}</span>
            </span>
            {settings.model === item.id && <IconCheck />}
          </button>
        ))}

        <p className="composer-pop-title composer-pop-title-split">{thinkingLabel}</p>
        <div
          className="composer-levels"
          role="radiogroup"
          aria-label={thinkingLabel}
          style={{ '--level-index': levelIndex } as CSSProperties}
        >
          {/* 选中的白块是一个滑动的块，换挡时横向滑过去，而不是原地闪现 */}
          <span className="composer-level-thumb" aria-hidden="true" />
          {THINKING_LEVELS.map(item => (
            <button
              className="composer-level"
              key={item.value}
              type="button"
              role="radio"
              aria-checked={settings.thinking === item.value}
              data-active={settings.thinking === item.value}
              title={item.desc}
              onClick={() => onChange({ ...settings, thinking: item.value })}
            >
              {item.label}
            </button>
          ))}
        </div>
        <p className="composer-pop-note">{level.desc}</p>
      </div>}
    </div>
  </div>
}

function IconCheck() {
  return (
    <svg className="composer-menu-check" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
      <path d="m3.5 8.5 3 3 6-7" />
    </svg>
  )
}
