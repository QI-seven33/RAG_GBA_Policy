import { useCallback, useEffect } from 'react'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { Header } from '../components/Header'
import { Hero } from '../components/Hero'
import { CityActs } from '../components/CityActs'
import { CityIndex } from '../components/CityIndex'
import { CityTicker, Concept, Manifesto } from '../components/Story'
import { Entry } from '../components/Entry'
import { Footer } from '../components/Footer'
import { bindAnchorLinks, jumpToY, startSmoothScroll, stopSmoothScroll } from '../lib/smoothScroll'
import { navigate } from '../lib/router'

gsap.registerPlugin(ScrollTrigger)

/** 首页。问答是站内的一个栏目，所以这里只负责把问题带过去，不再内嵌对话层。 */
export function HomePage() {
  /** 带着问题进对话页；没问题就只是打开对话。 */
  const ask = useCallback((question = '') => {
    const text = question.trim()
    navigate(text ? `/chat?ask=${encodeURIComponent(text)}` : '/chat')
  }, [])

  const askCity = useCallback(
    (city: string) => ask(`我想了解${city}的青年就业政策，需要先说明哪些毕业和就业情况？`),
    [ask],
  )

  useEffect(() => {
    // 滚轮交给平滑滚动接管：一格只推动 80px 目标，画面用插值追过去。
    // 减弱动态时这个函数返回 null，页面退回浏览器原生滚动。
    startSmoothScroll()
    const unbindAnchors = bindAnchorLinks()

    // 刷新后从首屏开始（除非地址里指定了锚点），避免恢复的滚动位置跳过入场。
    // 锚点要等 React 挂载后再滚，浏览器自己找不到还没渲染的目标。
    if ('scrollRestoration' in history) history.scrollRestoration = 'manual'
    const jump = () => {
      const id = location.hash.slice(1)
      const target = id ? document.getElementById(id) : null
      jumpToY(target ? Math.round(target.getBoundingClientRect().top + window.scrollY) : 0)
    }
    const frame = requestAnimationFrame(jump)

    // 字体加载完成后重新量一次，吸顶与遮罩的尺寸才不会偏
    document.fonts?.ready.then(() => ScrollTrigger.refresh())
    const timer = window.setTimeout(() => ScrollTrigger.refresh(), 1200)
    return () => {
      cancelAnimationFrame(frame)
      window.clearTimeout(timer)
      unbindAnchors()
      stopSmoothScroll()
    }
  }, [])

  return (
    <>
      <a className="skip-link" href="#index">
        跳到十一城索引
      </a>

      <Header onOpenChat={() => ask()} />

      <main>
        <Hero />
        <CityActs onAskCity={askCity} />
        <CityTicker />
        <CityIndex onAskCity={askCity} />
        <Concept />
        <Manifesto />
        <Entry onSubmit={ask} />
      </main>

      <Footer onOpenChat={() => ask()} />
    </>
  )
}
