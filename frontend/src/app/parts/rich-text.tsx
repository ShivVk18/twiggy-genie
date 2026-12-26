import type { ReactNode } from 'react'

/**
 * Genie's text, with **bold** and simple lists.
 *
 * It only ever makes React text and these few elements. There is no way from here to HTML, so a
 * reply or a dish called "<img onerror=…>" is shown letter by letter.
 */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*\n]+\*\*)/).map((part, i) =>
    i % 2 ? <strong key={i} className="font-semibold">{part.slice(2, -2)}</strong> : part,
  )
}

const BULLET = /^\s*[-*•]\s+/
const NUMBER = /^\s*\d+[.)]\s+/

export function RichText({ text }: { text: string }) {
  const blocks: { type: 'p' | 'ul' | 'ol'; lines: string[] }[] = []
  let fresh = true
  for (const line of text.split('\n')) {
    if (!line.trim()) {
      fresh = true
      continue
    }
    const type = BULLET.test(line) ? 'ul' : NUMBER.test(line) ? 'ol' : 'p'
    const last = blocks.at(-1)
    if (last && last.type === type && !(type === 'p' && fresh)) last.lines.push(line)
    else blocks.push({ type, lines: [line] })
    fresh = false
  }
  return (
    <div className="grid gap-2.5 break-words">
      {blocks.map(({ type, lines }, i) => {
        if (type === 'p') return <p key={i} className="whitespace-pre-line">{inline(lines.join('\n'))}</p>
        const items = lines.map((line, n) => <li key={n}>{inline(line.replace(type === 'ul' ? BULLET : NUMBER, ''))}</li>)
        return type === 'ul'
          ? <ul key={i} className="list-disc space-y-1 pl-5">{items}</ul>
          : <ol key={i} className="list-decimal space-y-1 pl-5">{items}</ol>
      })}
    </div>
  )
}
