import { Children, isValidElement, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import hljs from 'highlight.js/lib/core'
import java from 'highlight.js/lib/languages/java'
import javascript from 'highlight.js/lib/languages/javascript'
import typescript from 'highlight.js/lib/languages/typescript'
import python from 'highlight.js/lib/languages/python'
import json from 'highlight.js/lib/languages/json'
import xml from 'highlight.js/lib/languages/xml'
import css from 'highlight.js/lib/languages/css'
import bash from 'highlight.js/lib/languages/bash'
import sql from 'highlight.js/lib/languages/sql'
import { copyText } from '../lib/format'

for (const [name, grammar] of Object.entries({ java, javascript, typescript, python, json, xml, css, bash, sql })) {
  hljs.registerLanguage(name, grammar)
}

/** 只接管 Markdown 的代码块；行内代码仍由原来的 code 样式渲染。 */
export function CodeBlock({ children }: { children?: ReactNode }) {
  const element = Children.toArray(children).find(isValidElement<{ className?: string; children?: string }>)
  const code = typeof element?.props.children === 'string' ? element.props.children : ''
  const language = /language-([^\s]+)/.exec(element?.props.className ?? '')?.[1]?.toLowerCase() ?? ''
  const highlighted = useMemo(() => {
    if (!code || (language && !hljs.getLanguage(language))) return null
    return language ? hljs.highlight(code, { language, ignoreIllegals: true }) : hljs.highlightAuto(code)
  }, [code, language])
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'failed'>('idle')
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(timer.current), [])

  const copy = async () => {
    const ok = await copyText(code)
    setCopyState(ok ? 'copied' : 'failed')
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setCopyState('idle'), 1800)
  }

  if (!element) return <pre>{children}</pre>
  return <div className="md-code-block">
    <div className="md-code-toolbar">
      <span>{language || highlighted?.language || '代码'}</span>
      <button type="button" className="md-code-copy" onClick={copy} aria-label="复制代码">
        <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
          {copyState === 'copied' ? <path d="m3 8 3 3 7-7" /> : <>
            <rect x="5" y="5" width="8" height="8" rx="1.5" />
            <path d="M10.5 3H4a1 1 0 0 0-1 1v6.5" />
          </>}
        </svg>
        <span aria-live="polite">{copyState === 'copied' ? '已复制' : copyState === 'failed' ? '复制失败，请重试' : '复制代码'}</span>
      </button>
    </div>
    <pre>{highlighted
      // HTML 只来自高亮库对代码的转义结果，不直接插入模型输出的 HTML。
      ? <code className="hljs" dangerouslySetInnerHTML={{ __html: highlighted.value }} />
      : <code>{code}</code>}
    </pre>
  </div>
}
