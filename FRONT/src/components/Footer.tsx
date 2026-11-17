import { cities } from '../content'
import '../styles/home.css'

export function Footer({ onOpenChat }: { onOpenChat: () => void }) {
  return (
    <footer className="site-foot">
      <div className="foot-grid">
        <div className="foot-brand">
          <h3>
            无限探索
            <br />
            继续往前
          </h3>
          <p>Explore 面向粤港澳大湾区青年，提供就业政策查询与官方来源核对。城市影像来自 Wikimedia Commons，遵循各自许可。</p>
        </div>

        <div className="foot-col">
          <h4>Cities</h4>
          <div className="foot-cities">
            {cities.map(city => (
              <a href="#index" key={city.key}>
                {city.zh}
              </a>
            ))}
          </div>
        </div>

        <div className="foot-col">
          <h4>Browse</h4>
          <a href="#cities">四城叙事</a>
          <a href="#index">十一城索引</a>
          <a href="#shape">就业事项</a>
          <a href="#ask">问一个问题</a>
        </div>

        <div className="foot-col">
          <h4>Notes</h4>
          <a href="/explore-assets/SOURCES.md" target="_blank" rel="noreferrer">
            影像来源与许可 ↗
          </a>
          <a href="#home">回到顶部</a>
          <button type="button" onClick={onOpenChat}>
            开始对话
          </button>
        </div>
      </div>

      <div className="foot-word" aria-hidden="true">
        Explore
      </div>

      <div className="foot-bottom">
        <span>© 2026 EXPLORE / GBA</span>
        <span>22.15°N 114.15°E</span>
        <span>POLICY ANSWERS, WITH SOURCES</span>
      </div>
    </footer>
  )
}
