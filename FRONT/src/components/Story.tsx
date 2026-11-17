import { useEffect, useRef } from 'react'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { concept, tickerWords } from '../content'
import { CjkLine } from './CjkLine'
import '../styles/home.css'

gsap.registerPlugin(ScrollTrigger)

/** 城市跑马灯：纯 CSS 位移，不占用主线程。 */
export function CityTicker() {
  const items = [...tickerWords, ...tickerWords]
  return (
    <div className="ticker" aria-hidden="true">
      <div className="ticker-track">
        {items.map((word, i) => (
          <span className="ticker-item" key={`${word}-${i}`}>
            {word}
            <em>{String((i % 11) + 1).padStart(2, '0')}</em>
          </span>
        ))}
      </div>
    </div>
  )
}

/** 一二三十一：把一个湾区的结构讲清楚，而不是堆数字。 */
export function Concept() {
  const root = useRef<HTMLElement>(null)

  useEffect(() => {
    const el = root.current!
    const mm = gsap.matchMedia()

    mm.add('(prefers-reduced-motion: no-preference)', () => {
      gsap.from('.concept-num', {
        yPercent: 60,
        autoAlpha: 0,
        duration: 1.2,
        stagger: 0.1,
        ease: 'expo.out',
        scrollTrigger: { trigger: '.concept-grid', start: 'top 84%' },
      })
      gsap.from('.concept-word, .concept-note', {
        y: 16,
        autoAlpha: 0,
        duration: 0.9,
        stagger: 0.06,
        ease: 'power3.out',
        scrollTrigger: { trigger: '.concept-grid', start: 'top 80%' },
      })
      gsap.from('.concept-statement', {
        y: 28,
        autoAlpha: 0,
        duration: 1,
        ease: 'power3.out',
        scrollTrigger: { trigger: '.concept-foot', start: 'top 88%' },
      })
    })

    return () => mm.revert()
  }, [])

  return (
    <section className="concept" id="shape" ref={root} aria-labelledby="concept-title">
      <div className="concept-head">
        <span className="label">03 — Check the conditions</span>
        <h2 className="display display-m" id="concept-title" style={{ textAlign: 'right' }}>
          把条件说清楚
        </h2>
      </div>

      <div className="concept-grid">
        {concept.map(item => (
          <div className="concept-cell" key={item.num}>
            <span className="concept-num">{item.num}</span>
            <span className="concept-word">{item.word}</span>
            <span className="concept-note">{item.note}</span>
          </div>
        ))}
      </div>

      <div className="concept-foot">
        <p className="concept-statement">先确认适用，再了解申领。</p>
        <p>
          青年年龄、毕业年限、社保要求和申请主体，都应按具体政策核对。信息不足时先补充条件，不把相近补贴当作同一事项。
        </p>
      </div>
    </section>
  )
}

/** 宣言带：整页唯一一块大面积颜色，用来喘口气。 */
export function Manifesto() {
  const root = useRef<HTMLElement>(null)

  useEffect(() => {
    const el = root.current!
    const mm = gsap.matchMedia()

    mm.add('(prefers-reduced-motion: no-preference)', () => {
      const lines = gsap.utils.toArray<HTMLElement>('.quote-title .mask > span', el)
      // 原 gsap.set(lines, { yPercent: 106 }) 会把标题整个移出遮罩；
      // 如果滚动触发未发生，就只剩空白。改为始终可读的小幅位移。
      gsap.fromTo(lines, { y: 14, yPercent: 0 }, {
        y: 0,
        yPercent: 0,
        duration: 1.4,
        stagger: 0.12,
        ease: 'expo.out',
        scrollTrigger: { trigger: el, start: 'top 90%', once: true },
      })
    })

    return () => mm.revert()
  }, [])

  return (
    <section className="quote" ref={root} aria-labelledby="quote-title">
      <div className="quote-layout">
      <h2 className="quote-title" id="quote-title">
        <span className="mask">
          <span>
            <CjkLine text="面向湾区" />
          </span>
        </span>
        <span className="mask">
          <span>
            <CjkLine text="走向职场" />
          </span>
        </span>
      </h2>
      <div className="quote-detail">
        <span className="label">Your next step</span>
        <h3>把就业的下一步，说具体</h3>
        <p>
          准备求职、参加见习，还是已经入职？把城市、毕业时间与就业状态带进对话，
          从适用对象到申请材料，顺着官方来源逐项核对。
        </p>
        <ul className="quote-topics" aria-label="可以探索的方向">
          <li>求职与见习</li>
          <li>就业补贴</li>
          <li>港澳青年就业</li>
        </ul>
        <a className="quote-link" href="#index">从一座城市开始 <span aria-hidden="true">↗</span></a>
      </div>
      </div>
      <div className="quote-foot">
        <span className="label">A bay is a neighbourhood</span>
        <span>写给准备迈向职场的青年</span>
      </div>
    </section>
  )
}
