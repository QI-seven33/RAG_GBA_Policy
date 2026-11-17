import { useEffect, useRef, useState } from 'react'
import { gsap } from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { sampleQuestions } from '../content'
import '../styles/home.css'

gsap.registerPlugin(ScrollTrigger)

/** 入口：整页唯一的功能区，只做一件事——把一个问题交给后端。 */
export function Entry({ onSubmit }: { onSubmit: (question: string) => void }) {
  const [value, setValue] = useState('')
  const root = useRef<HTMLElement>(null)

  useEffect(() => {
    const el = root.current!
    const mm = gsap.matchMedia()
    mm.add('(prefers-reduced-motion: no-preference)', () => {
      gsap.from('.entry h2, .entry-side p, .entry-form, .entry-chips, .entry-fine', {
        y: 26,
        autoAlpha: 0,
        duration: 1,
        stagger: 0.09,
        ease: 'power3.out',
        scrollTrigger: { trigger: el, start: 'top 72%' },
      })
    })
    return () => mm.revert()
  }, [])

  const send = (question: string) => {
    const text = question.trim()
    if (!text) return
    onSubmit(text)
  }

  return (
    <section className="entry" id="ask" ref={root} aria-labelledby="entry-title">
      <div className="entry-grid">
        <div>
          <span className="label">04 — Entry</span>
          <h2 id="entry-title">
            你想了解
            <br />
            哪座城市的就业政策？
          </h2>
        </div>
        <div className="entry-side">
          <p>
            说出城市、毕业时间和就业阶段，不必先知道文件叫什么。先核对适用对象，再了解补贴条件、申请材料与办理流程。
          </p>
        </div>
      </div>

      <form
        className="entry-form"
        onSubmit={event => {
          event.preventDefault()
          send(value)
        }}
      >
        <label className="sr-only" htmlFor="entry-question">
          你的问题
        </label>
        <input
          className="entry-input"
          id="entry-question"
          value={value}
          onChange={event => setValue(event.target.value)}
          placeholder="例如：我毕业一年，在广州灵活就业，能申请什么补贴？"
          autoComplete="off"
        />
        <button className="pill entry-submit" type="submit">
          开始对话
          <span className="pill-icon" aria-hidden="true">
            ↗
          </span>
        </button>
      </form>

      <div className="entry-chips">
        {sampleQuestions.map(question => (
          <button
            className="entry-chip"
            type="button"
            key={question}
            onClick={() => {
              setValue(question)
              send(question)
            }}
          >
            {question}
          </button>
        ))}
      </div>

      <div className="entry-fine">
        <span>资料覆盖与政策条件以实际检索结果为准，不能替代主管部门的资格审核。</span>
        <span>政策信息请以主管部门发布的原文为准。</span>
      </div>
    </section>
  )
}
