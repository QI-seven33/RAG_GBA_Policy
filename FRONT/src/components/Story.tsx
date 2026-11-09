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
        <span className="label">03 — How it is put together</span>
        <h2 className="display display-m" id="concept-title" style={{ textAlign: 'right' }}>
          不是一串数字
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
        <p className="concept-statement">差异不是距离，而是密度。</p>
        <p>
          一个湾区里同时存在三种货币、三种法律习惯和十一种城市气质。理解这一点，比记住任何一个数字都有用。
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
      const lines = gsap.utils.toArray<HTMLElement>('.quote p .mask > span', el)
      gsap.set(lines, { yPercent: 106 })
      gsap.to(lines, {
        yPercent: 0,
        duration: 1.4,
        stagger: 0.12,
        ease: 'expo.out',
        scrollTrigger: { trigger: el, start: 'top 62%' },
      })
    })

    return () => mm.revert()
  }, [])

  return (
    <section className="quote" ref={root} aria-label="湾区宣言">
      <p>
        <span className="mask">
          <span>
            <CjkLine text="一湾之内" />
          </span>
        </span>
        <span className="mask">
          <span>
            <CjkLine text="皆是同城" />
          </span>
        </span>
      </p>
      <div className="quote-foot">
        <span className="label">A bay is a neighbourhood</span>
        <span>写给还在挑城市的人</span>
      </div>
    </section>
  )
}
