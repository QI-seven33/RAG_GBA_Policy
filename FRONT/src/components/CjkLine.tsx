/**
 * 中文标点挤压。全角标点自带半角空白，出现在行中时会把标题撑出空洞。
 * 行末标点不处理——它会被遮罩裁掉，所以大标题一律不带行末标点。
 */
const PUNCT = /([，。、；：？！])/

export function CjkLine({ text }: { text: string }) {
  const parts = text.split(PUNCT)
  return (
    <>
      {parts.map((part, index) =>
        PUNCT.test(part) ? (
          <i className="punct" key={index}>
            {part}
          </i>
        ) : (
          part
        ),
      )}
    </>
  )
}
