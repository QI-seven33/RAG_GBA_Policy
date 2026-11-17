import { hrefFor } from '../lib/router'
import '../styles/home.css'
import '../styles/app.css'

/**
 * 尚未开放的栏目。
 *
 * 不摆假数据：写清楚这里将来放什么，以及现在能去哪里，比一张空表格诚实。
 * 顶栏只留一个返回入口——这两个栏目暂时靠地址进入，不放导航。
 */
export function PlaceholderPage({
  kicker,
  title,
  lead,
  items,
}: {
  kicker: string
  title: string
  lead: string
  items: string[]
}) {
  return (
    <div className="ws ws-plain">
      <div className="plain-top">
        <a className="plain-back" href={hrefFor('/')}>
          <svg
            viewBox="0 0 24 24"
            width="16"
            height="16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.7"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M19 12H5M11 6l-6 6 6 6" />
          </svg>
          返回
        </a>
      </div>

      <main className="plain">
        <div className="plain-card">
          <span className="label">{kicker}</span>
          <h1>{title}</h1>
          <p className="plain-lead">{lead}</p>

          <ul className="plain-list">
            {items.map(item => (
              <li key={item}>{item}</li>
            ))}
          </ul>

          <div className="plain-foot">
            <span className="plain-state">尚未开放</span>
            <a className="upill" href={hrefFor('/chat')}>
              先去政策问答
              <span aria-hidden="true">↗</span>
            </a>
          </div>
        </div>
      </main>
    </div>
  )
}
