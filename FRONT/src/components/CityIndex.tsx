import { useEffect, useRef } from 'react'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { cities, imgSrc, imgSrcSet } from '../content'
import '../styles/home.css'

gsap.registerPlugin(ScrollTrigger)

/**
 * 十一城索引：编辑式目录。悬停时跟随指针浮出该城影像，
 * 键盘聚焦也能看到同一张图（图片锚定在行的右侧）。
 */
export function CityIndex({ onAskCity }: { onAskCity: (city: string) => void }) {
  const root = useRef<HTMLElement>(null)
  const peek = useRef<HTMLDivElement>(null)
  const peekImg = useRef<HTMLImageElement>(null)

  useEffect(() => {
    const el = root.current!
    const mm = gsap.matchMedia()

    mm.add('(prefers-reduced-motion: no-preference)', () => {
      gsap.from('.index-head > *', {
        y: 26,
        autoAlpha: 0,
        duration: 1,
        stagger: 0.08,
        ease: 'power3.out',
        scrollTrigger: { trigger: el, start: 'top 78%' },
      })
      gsap.from('.index-row', {
        y: 20,
        autoAlpha: 0,
        duration: 0.8,
        stagger: 0.045,
        ease: 'power3.out',
        scrollTrigger: { trigger: '.index-list', start: 'top 86%' },
      })
    })

    return () => mm.revert()
  }, [])

  useEffect(() => {
    if (!window.matchMedia('(pointer: fine)').matches) return
    const el = peek.current
    if (!el) return
    const x = gsap.quickTo(el, 'x', { duration: 0.62, ease: 'power3.out' })
    const y = gsap.quickTo(el, 'y', { duration: 0.62, ease: 'power3.out' })
    gsap.set(el, { xPercent: -50, yPercent: -50, x: window.innerWidth * 0.6, y: window.innerHeight * 0.5 })

    const move = (event: PointerEvent) => {
      x(event.clientX + 150)
      y(event.clientY)
    }
    window.addEventListener('pointermove', move, { passive: true })
    return () => window.removeEventListener('pointermove', move)
  }, [])

  const show = (base: string) => {
    const el = peek.current
    const image = peekImg.current
    if (!el || !image) return
    const city = cities.find(item => item.image.base === base)
    if (!city) return
    image.srcset = imgSrcSet(city.image)
    image.sizes = '240px'
    image.src = imgSrc(city.image)
    el.dataset.on = 'true'
  }

  const hide = () => {
    if (peek.current) peek.current.dataset.on = 'false'
  }

  return (
    <section className="index" id="index" ref={root} aria-labelledby="index-title">
      <div className="index-head">
        <div>
          <span className="label">02 — Eleven cities</span>
          <h2 className="display display-l" id="index-title">
            十一座城市
            <br />
            一套生活半径
          </h2>
        </div>
        <div className="index-head-right">
          <p>
            同一个湾区，十一种节奏。城市之间不是竞争关系，是可以互相借用的条件——早上在深圳开会，下午在香港签合同，晚上回广州吃饭。
          </p>
          <div className="index-count">
            <b>11</b>
            <span>座城市 / 3 个关税区 / 2 种制度</span>
          </div>
        </div>
      </div>

      <ol className="index-list">
        {cities.map((city, i) => (
          <li key={city.key}>
            <button
              className="index-row"
              type="button"
              onPointerEnter={() => show(city.image.base)}
              onPointerLeave={hide}
              onFocus={() => show(city.image.base)}
              onBlur={hide}
              onClick={() => onAskCity(city.zh)}
            >
              <span className="index-no">{String(i + 1).padStart(2, '0')}</span>
              <span className="index-zh">{city.zh}</span>
              <span className="index-en">{city.en}</span>
              <span className="index-tag">{city.tag}</span>
              <span className="index-go" aria-hidden="true">
                ↗
              </span>
            </button>
          </li>
        ))}
      </ol>

      <div className="index-foot">
        <span className="label">Hover to preview · click to ask</span>
        <span>城市顺序不代表规模，只按地图从东往西。</span>
      </div>

      <div className="index-peek" ref={peek} aria-hidden="true">
        <img ref={peekImg} alt="" decoding="async" />
      </div>
    </section>
  )
}
