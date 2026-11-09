import { AppHeader } from '../components/AppHeader'
import { hrefFor } from '../lib/router'
import '../styles/home.css'
import '../styles/app.css'

/**
 * 尚未开放的栏目。
 *
 * 不摆假数据：写清楚这里将来放什么，以及现在能去哪里，比一张空表格诚实。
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
      <AppHeader />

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
