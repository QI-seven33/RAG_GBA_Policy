import { useEffect, useRef } from 'react'
import { gsap } from 'gsap'
import { cities, hero, imgSrc, imgSrcSet } from '../content'
import { CjkLine } from './CjkLine'
import '../styles/home.css'

/**
 * 首屏：十一座城市的影像漂浮在标题背后。
 * 三层结构避免动画互相覆盖——.chip 定位与旋转、.chip-drift 承接滚动、
 * .chip-move 承接漂浮（CSS 动画）与指针推场。
 */

/** 图片真正能画出来之后才挂投影：load 只表示字节到齐，decode 才算解码完，
    否则纸底上会先浮起一个只有影子的空框，照片才补进去。 */
const markReady = (img: HTMLImageElement | null) => {
  if (!img) return
  const done = () => img.closest('.chip')?.setAttribute('data-ready', 'true')
  if (img.complete && img.naturalWidth > 0) {
    img.decode().then(done, done)
  } else {
    img.addEventListener('load', () => void img.decode().then(done, done), { once: true })
  }
}

export function Hero() {
  const root = useRef<HTMLElement>(null)

  useEffect(() => {
    const el = root.current!
    const mm = gsap.matchMedia()

    mm.add('(prefers-reduced-motion: no-preference)', () => {
      const lines = gsap.utils.toArray<HTMLElement>('.hero-title .mask > span', el)
      const chips = gsap.utils.toArray<HTMLElement>('.chip', el)
      const meta = gsap.utils.toArray<HTMLElement>('.hero-mark, .hero-coord, .hero-en', el)
      const foot = gsap.utils.toArray<HTMLElement>('.hero-deck, .hero-cue', el)

      gsap.set(lines, { yPercent: 118 })
      gsap.set(chips, { autoAlpha: 0, scale: 0.86 })
      gsap.set(meta, { autoAlpha: 0, y: 12 })
      gsap.set(foot, { autoAlpha: 0, y: 16 })

      const intro = gsap.timeline({ delay: 0.18, defaults: { ease: 'expo.out' } })
      intro
        .to(lines, { yPercent: 0, duration: 1.6, stagger: 0.1 })
        .to(chips, { autoAlpha: 1, scale: 1, duration: 1.35, stagger: 0.06, ease: 'power3.out' }, 0.22)
        .to(meta, { autoAlpha: 1, y: 0, duration: 0.95, stagger: 0.08 }, 0.42)
        .to(foot, { autoAlpha: 1, y: 0, duration: 0.95, stagger: 0.08 }, 0.98)

      // 滚动时按景深把影像往上带走，制造页面纵深
      chips.forEach(chip => {
        const depth = Number(chip.dataset.depth || 0.5)
        gsap.to(chip.querySelector('.chip-drift'), {
          y: -(70 + depth * 250),
          ease: 'none',
          // 不平滑 scrub：滚动的缓动已经在 smoothScroll 里做过了，这里再拖一次会明显落后
          scrollTrigger: { trigger: el, start: 'top top', end: 'bottom top', scrub: true },
        })
      })

      // 每张卡片的漂浮相位：幅度看景深，快慢看序号，负延迟让它们错开起步
      chips.forEach((chip, i) => {
        const depth = Number(chip.dataset.depth || 0.5)
        const move = chip.querySelector('.chip-move') as HTMLElement
        move.style.setProperty('--fx', `${(5 + depth * 9).toFixed(1)}px`)
        move.style.setProperty('--fy', `${(-7 - depth * 11).toFixed(1)}px`)
        move.style.setProperty('--fr', `${((depth - 0.5) * 1.5).toFixed(2)}deg`)
        move.style.setProperty('--fdur', `${(11 + (i % 5) * 1.8).toFixed(1)}s`)
        move.style.setProperty('--fdelay', `${(-i * 1.4).toFixed(1)}s`)
      })

      // 指针只推动整片影像场，不逐张推。十一张卡片各自跟手会互相打架，
      // 整组一起偏移反而像画面在呼吸，而且每帧只写一个 transform。
      const field = el.querySelector('.hero-chips') as HTMLElement
      const aim = { tx: 0, ty: 0 }
      const now = { x: 0, y: 0 }

      const onMove = (event: PointerEvent) => {
        if (event.pointerType === 'touch') return
        aim.tx = (event.clientX / window.innerWidth - 0.5) * 2
        aim.ty = (event.clientY / window.innerHeight - 0.5) * 2
      }

      const follow = () => {
        now.x += (aim.tx - now.x) * 0.055
        now.y += (aim.ty - now.y) * 0.055
        if (Math.abs(aim.tx - now.x) < 0.0008 && Math.abs(aim.ty - now.y) < 0.0008) return
        field.style.transform = `translate3d(${(-now.x * 16).toFixed(2)}px, ${(-now.y * 11).toFixed(2)}px, 0)`
      }

      window.addEventListener('pointermove', onMove, { passive: true })
      gsap.ticker.add(follow)

      return () => {
        window.removeEventListener('pointermove', onMove)
        gsap.ticker.remove(follow)
        field.style.transform = ''
      }
    })

    return () => mm.revert()
  }, [])

  return (
    <section className="hero" id="home" ref={root} aria-label="粤港澳大湾区首屏">
      <div className="hero-chips" aria-hidden="true">
        {cities.map(city => (
          <div
            className="chip"
            key={city.key}
            data-depth={city.spot.depth}
            style={
              {
                '--w': `${city.spot.w}px`,
                '--rot': `${city.spot.rot}deg`,
                '--x': city.spot.x,
                '--y': city.spot.y,
              } as React.CSSProperties
            }
          >
            <div className="chip-drift">
              <div className="chip-move">
                <img
                  ref={markReady}
                  src={imgSrc(city.image)}
                  srcSet={imgSrcSet(city.image)}
                  sizes="180px"
                  alt=""
                  loading="eager"
                  decoding="async"
                />
                <b>{city.zh}</b>
              </div>
            </div>
          </div>
        ))}
      </div>

      <div className="hero-frame" aria-hidden="true">
        <div className="hero-frame-top">
          <span className="hero-mark">
            <span className="label">{hero.eyebrowEn}</span>
            <i />
            <span className="label-zh">{hero.eyebrow}</span>
          </span>
          <span className="hero-coord">{hero.coord}</span>
        </div>
      </div>

      <div className="hero-core">
        <h1 className="hero-title">
          {hero.title.map(line => (
            <span className="mask" key={line}>
              <span>
                <CjkLine text={line} />
              </span>
            </span>
          ))}
        </h1>
        <p className="hero-en">{hero.titleEn}</p>
      </div>

      <p className="hero-deck">{hero.deck}</p>
      <span className="hero-cue">
        向下漫游
        <i aria-hidden="true" />
      </span>
    </section>
  )
}
