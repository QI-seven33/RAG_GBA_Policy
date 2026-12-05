import type { ChatRuntime } from '../lib/chat'
import { AnswerBody } from './AnswerBody'
import { MessageRuntime } from './MessageRuntime'

export function AnswerTimeline({ text, runtime, streaming }: { text: string; runtime?: ChatRuntime; streaming: boolean }) {
  const characters = Array.from(text)
  const start = Math.max(0, Math.min(characters.length, runtime?.answerStart ?? 0))
  const intermediateText = characters.slice(0, start).join('')
  const answerText = characters.slice(start).join('')
  return <>
    {runtime && <MessageRuntime runtime={runtime} intermediateText={intermediateText} />}
    {answerText ? <AnswerBody text={answerText} streaming={streaming} /> : null}
  </>
}
