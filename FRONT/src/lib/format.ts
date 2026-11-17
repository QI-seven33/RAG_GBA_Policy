/** 时间与剪贴板的小工具，避免在组件里重复写。 */

const MINUTE = 60_000
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR

/** 会话列表里的时间：今天给时刻，更早给日期，读起来比完整时间戳轻。 */
export function listTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''

  const now = new Date()
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const diff = now.getTime() - date.getTime()

  if (diff < MINUTE) return '刚刚'
  if (diff < HOUR) return `${Math.floor(diff / MINUTE)} 分钟前`
  if (date.getTime() >= startOfToday) {
    return `${pad(date.getHours())}:${pad(date.getMinutes())}`
  }
  if (date.getTime() >= startOfToday - DAY) return '昨天'
  if (date.getFullYear() === now.getFullYear()) {
    return `${date.getMonth() + 1} 月 ${date.getDate()} 日`
  }
  return `${date.getFullYear()}/${date.getMonth() + 1}/${date.getDate()}`
}

/** 消息时间：只到分钟。 */
export function clockTime(ms: number | null | undefined): string {
  if (!ms) return ''
  const date = new Date(ms)
  if (Number.isNaN(date.getTime())) return ''
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** 消息下方的时间戳，写法照 Umi：`11/09, 16:40`。 */
export function stampTime(ms: number | null | undefined): string {
  if (!ms) return ''
  const date = new Date(ms)
  if (Number.isNaN(date.getTime())) return ''
  const day = `${pad(date.getMonth() + 1)}/${pad(date.getDate())}`
  return `${day}, ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** 剪贴板在非安全上下文里可能不存在，失败就算了。 */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}

function pad(value: number): string {
  return String(value).padStart(2, '0')
}
