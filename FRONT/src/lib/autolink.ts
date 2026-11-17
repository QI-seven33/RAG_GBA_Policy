/**
 * 把正文里裸写的网址变成可点的链接。
 *
 * 模型经常把「原文出处：https://…」直接写进句子，Markdown 不会为裸网址生成 <a>，
 * 读者只能手动复制。GFM 的 autolink literal 只认 https:// 开头且不认中文标点结尾，
 * 这里自己走一遍文本节点，字符集直接取 RFC 3986 的保留字与未保留字：
 *
 *   /(?:https?:\/\/|www\.)[A-Za-z0-9\-._~:/?#[\]@!$&'()*+,;=%]+/gi
 *
 * 不用「\S 一直取到空白」是因为中文文章里地址后面紧跟的常常是「，」「）」「。」，
 * 那样会把标点甚至后半句一起吞进链接。中文本身也不在字符集里，命中自然在汉字处停下。
 * 收尾的标点单独剪掉，并保留成对的括号。
 */

type MdNode = {
  type: string
  value?: string
  url?: string
  children?: MdNode[]
}

const URL_RE = /(?:https?:\/\/|www\.)[A-Za-z0-9\-._~:/?#[\]@!$&'()*+,;=%]+/gi

/** 成对出现的括号不算标点，例如维基链接里本来就带「)」。 */
const PAIRS: Record<string, string> = { ')': '(', ']': '[', '}': '{' }

export function remarkAutolink() {
  return (tree: unknown) => {
    walk(tree as MdNode)
  }
}

function walk(node: MdNode) {
  if (!node.children || !node.children.length) return

  const next: MdNode[] = []
  for (const child of node.children) {
    if (child.type === 'text' && typeof child.value === 'string') {
      next.push(...split(child.value))
      continue
    }
    // 已经是链接的不再进去，否则会套一层链接
    if (child.type !== 'link' && child.type !== 'linkReference') walk(child)
    next.push(child)
  }
  node.children = next
}

function split(text: string): MdNode[] {
  const out: MdNode[] = []
  let last = 0

  URL_RE.lastIndex = 0
  let hit = URL_RE.exec(text)
  while (hit) {
    const [whole, trail] = trimTail(hit[0])
    if (!whole) break

    if (hit.index > last) out.push({ type: 'text', value: text.slice(last, hit.index) })
    out.push({
      type: 'link',
      url: /^https?:\/\//i.test(whole) ? whole : `https://${whole}`,
      children: [{ type: 'text', value: whole }],
    })
    if (trail) out.push({ type: 'text', value: trail })

    last = hit.index + hit[0].length
    hit = URL_RE.exec(text)
  }

  if (!out.length) return [{ type: 'text', value: text }]
  if (last < text.length) out.push({ type: 'text', value: text.slice(last) })
  return out
}

/** 剪掉紧贴在地址后面的标点，返回值是 [地址, 标点]。 */
function trimTail(url: string): [string, string] {
  let end = url.length

  while (end > 0) {
    const ch = url[end - 1]

    if (/[.,;:!?，。；：！？、"'”’…]/.test(ch)) {
      end -= 1
      continue
    }

    const open = PAIRS[ch]
    if (open) {
      const head = url.slice(0, end)
      const opens = head.split(open).length - 1
      const closes = head.split(ch).length - 1
      if (closes >= opens) {
        end -= 1
        continue
      }
    }

    break
  }

  return [url.slice(0, end), url.slice(end)]
}
