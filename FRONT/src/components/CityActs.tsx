import { Fragment, useEffect, useRef } from 'react'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { acts, imgSrc, imgSrcSet } from '../content'
import { CjkLine } from './CjkLine'
import '../styles/home.css'

gsap.registerPlugin(ScrollTrigger)

/**
 * 四城叙事：每个段落 100svh 吸顶，后一段从下方覆盖前一段，
 * 形成纸张一样的堆叠。影像在段落内部缓慢推近，文字用遮罩升起。
 *
 * 段与段之间放一段 .act-hold 的空白（本身被前一张图盖住，看不见）：
 * 吸顶段落的高度固定 100svh，两张图之间如果紧挨着，下一张会紧跟着滑上来，
 * 滚轮一动就换一张、永远停不住。空白把两张图的到达时间拉开，
 * 每张图都能在满屏状态下停一会儿。
 */
export function CityActs({ onAskCity }: { onAskCity: (city: string) => void }) {
  const root = useRef<HTMLElement>(null)

  useEffect(() => {
    const el = root.current!
    const mm = gsap.matchMedia()

    mm.add('(prefers-reduced-motion: no-preference)', () => {
      const panels = gsap.utils.toArray<HTMLElement>('.act', el)

      panels.forEach(panel => {
        const image = panel.querySelector<HTMLElement>('.act-media img')!
        const city = panel.querySelector<HTMLElement>('.act-city .mask > span')!
        const en = panel.querySelector<HTMLElement>('.act-en')!
        const line = panel.querySelector<HTMLElement>('.act-line')!
        const bottom = panel.querySelector<HTMLElement>('.act-bottom')!

        gsap.from(city, {
          yPercent: 112,
          duration: 1.25,
          ease: 'expo.out',
          scrollTrigger: { trigger: panel, start: 'top 88%' },
        })

        gsap.from([en, line, bottom], {
          autoAlpha: 0,
          y: 22,
          duration: 1,
          stagger: 0.1,
          ease: 'power3.out',
          scrollTrigger: { trigger: panel, start: 'top 80%' },
        })

        // 只做纵向位移：缩放是静态的（CSS 里给了 1.12 的余量），
        // 这样浏览器不必每帧重新栅格化一张 2560px 的照片。
        gsap.fromTo(
          image,
          { yPercent: -3.2 },
          {
            yPercent: 3.2,
            ease: 'none',
            scrollTrigger: { trigger: panel, start: 'top bottom', end: 'bottom top', scrub: true },
          },
        )
      })
    })

    return () => mm.revert()
  }, [])

  return (
    <section className="acts" id="cities" ref={root} aria-label="广深港澳四城">
      {acts.map((act, i) => (
        <Fragment key={act.key}>
          {i > 0 && <div className="act-hold" aria-hidden="true" />}
          <article className="act">
            <div className="act-media">
              <img
                src={imgSrc(act.image)}
                srcSet={imgSrcSet(act.image)}
                sizes="(max-width: 860px) 200vw, 100vw"
                alt={act.image.alt}
                loading="eager"
                decoding="async"
                style={{ objectPosition: act.image.position }}
              />
            </div>
            <div className="act-veil" aria-hidden="true" />
            <div className="act-grain" aria-hidden="true" />

            <div className="act-top">
              <div className="act-top-group">
                <span className="act-no">
                  {act.no} <em>/ 04</em>
                </span>
                <span className="pill act-pill">{act.pill}</span>
              </div>
              <span className="act-coord">{act.coord}</span>
            </div>

            <div className="act-inner">
              <h2 className="act-city">
                <span className="mask">
                  <span>{act.zh}</span>
                </span>
              </h2>
              <p className="act-en">{act.en}</p>
              <p className="act-line">
                {act.line.map(text => (
                  <span key={text}>
                    <CjkLine text={text} />
                    <br />
                  </span>
                ))}
              </p>

              <div className="act-bottom">
                <div>
                  <p className="act-lede">{act.lede}</p>
                  <ul className="act-tags">
                    {act.tags.map(tag => (
                      <li key={tag}>{tag}</li>
                    ))}
                  </ul>
                </div>

                <div className="act-side">
                  <div className="act-progress" aria-hidden="true">
                    {acts.map((item, k) => (
                      <i key={item.key} data-on={k <= i} />
                    ))}
                  </div>
                  <button
                    className="pill act-cta"
                    type="button"
                    onClick={() => onAskCity(act.zh)}
                  >
                    问这座城
                    <span className="pill-icon" aria-hidden="true">
                      ↗
                    </span>
                  </button>
                </div>
              </div>
            </div>
          </article>
        </Fragment>
      ))}
      {/* 收尾的那一段空白：没有它，最后一张图到达满屏的同时就开始离场，
          四张里唯独它停不住。它的高度正好等于末段能吸顶的距离。 */}
      <div className="act-hold" aria-hidden="true" />
    </section>
  )
}
