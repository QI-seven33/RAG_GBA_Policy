import Markdown from 'react-markdown'
import remarkBreaks from 'remark-breaks'
import remarkGfm from 'remark-gfm'

/**
 * 回答正文。模型输出的是 Markdown，直接当纯文本渲染会把 `**条件**` 和编号列表
 * 原样显示出来，所以这里交给 react-markdown 处理。
 *
 * 额外开 remark-breaks：政策回答习惯一句一行（「依据：……」独占一行），
 * 按 CommonMark 单个换行会被吞成空格，读起来就糊成一段。
 *
 * 不开启 rehype-raw：模型输出里的 HTML 一律当文本，避免注入。
 */
export function AnswerBody({ text, streaming }: { text: string; streaming: boolean }) {
  return (
    <div className="md" data-streaming={streaming}>
      <Markdown
        remarkPlugins={[remarkGfm, remarkBreaks]}
        components={{
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noreferrer noopener">
              {children}
            </a>
          ),
          table: ({ children }) => (
            <div className="md-table">
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {text}
      </Markdown>
    </div>
  )
}
