import Lenis from 'lenis'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'

/**
 * 滚轮节奏。
 *
 * 浏览器的原生滚轮是一格一格「跳」的：Windows 上 Chrome 一格 deltaY ≈ 100px，
 * 而且是瞬移，中间没有帧。页面里所有滚动驱动的动画（GSAP scrub）也就跟着一格一跳，
 * 看着就是掉帧——其实帧率没问题，是根本没有中间状态可以画。
 *
 * 这里换成「滚轮只改目标位置，画面用插值追过去」：
 * 一格滚轮把目标推 72px，画面用二十来帧追过去。距离没变短，但每一格都看得见了。
 */
export const scrollTuning = {
  /** 每帧追近剩余距离的比例。0.11 在 60 帧下约 0.35 秒走完一格，再小就显得黏。 */
  lerp: 0.11,
  /** 一格滚轮的位移倍数。Chrome 一格约 100px × 0.72 = 72px。 */
  wheel: 0.72,
  /** 触屏手指位移的倍数。手机本身有原生惯性，稍微放大一点才跟得上。 */
  touch: 1.6,
}

/**
 * 一张全屏照片占多少滚动距离（数值写在 home.css 的 .act-hold 里）。
 *
 * 视口 900px、一格 72px 时：
 *   切换过程 100svh = 900px  → 12.5 格，照片从下方推上来
 *   静止停留  62svh = 558px  →  7.8 格，画面完全不动
 *   一图合计 1458px          → 20 格
 *
 * 想让照片多停一会儿，只调 .act-hold 的高度，别动滚动速度——
 * 改速度会把所有段落一起改掉，改停留只影响这一段。
 */

let lenis: Lenis | null = null
let ticker: ((time: number) => void) | null = null

/** 启动平滑滚动。减弱动态时返回 null，页面退回浏览器原生滚动。 */
export function startSmoothScroll(): Lenis | null {
  if (lenis) return lenis
  if (typeof window === 'undefined') return null
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return null

  lenis = new Lenis({
    lerp: scrollTuning.lerp,
    wheelMultiplier: scrollTuning.wheel,
    touchMultiplier: scrollTuning.touch,
    smoothWheel: true,
    // 触屏不做接管：iOS 的原生惯性比任何 JS 模拟都好
    syncTouch: false,
  })

  // 每次滚动都让 ScrollTrigger 重新算一遍，两者读的是同一个 scrollY
  lenis.on('scroll', ScrollTrigger.update)

  // 用 GSAP 的时钟推进 Lenis：同一帧里先推进滚动、再跑补间，
  // 滚动驱动的动画不会比滚动本身晚一帧。
  ticker = (time: number) => {
    lenis?.raf(time * 1000)
  }
  gsap.ticker.add(ticker)
  // Lenis 自己的插值已经处理了掉帧，GSAP 不必再补lag，否则卡一下会突然跳一大段
  gsap.ticker.lagSmoothing(0)

  document.documentElement.classList.add('has-smooth-scroll')
  return lenis
}

export function stopSmoothScroll() {
  if (ticker) gsap.ticker.remove(ticker)
  ticker = null
  lenis?.destroy()
  lenis = null
  document.documentElement.classList.remove('has-smooth-scroll')
}

/** 对话层这类浮层打开时把页面定住，否则背后的内容还在跟着滚。 */
export function lockScroll(locked: boolean) {
  if (!lenis) {
    document.body.style.overflow = locked ? 'hidden' : ''
    return
  }
  if (locked) lenis.stop()
  else lenis.start()
}

/** 导航与页脚的锚点都走这里，避免浏览器先瞬移再被平滑滚动追一次。 */
export function scrollToY(y: number) {
  if (lenis) {
    lenis.scrollTo(y, { duration: 1.15 })
    return
  }
  window.scrollTo({ top: y, behavior: 'smooth' })
}

export function jumpToY(y: number) {
  if (lenis) {
    lenis.scrollTo(y, { immediate: true })
    return
  }
  window.scrollTo(0, y)
}

/** 把页内所有 # 链接交给平滑滚动，返回解绑函数。 */
export function bindAnchorLinks(): () => void {
  const onClick = (event: MouseEvent) => {
    const target = event.target as Element | null
    const link = target?.closest?.('a[href^="#"]') as HTMLAnchorElement | null
    if (!link) return
    const id = link.getAttribute('href')?.slice(1)
    if (!id) return
    const node = document.getElementById(id)
    if (!node) return
    event.preventDefault()
    scrollToY(node.getBoundingClientRect().top + window.scrollY)
    history.replaceState(null, '', `#${id}`)
  }
  document.addEventListener('click', onClick)
  return () => document.removeEventListener('click', onClick)
}
