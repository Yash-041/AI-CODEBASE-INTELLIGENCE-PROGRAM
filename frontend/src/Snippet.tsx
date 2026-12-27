import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { lineLink } from './format'
import type { Token } from './highlight'
import { CopyButton } from './ui'

/** Lines of a file, in colour, with a link to them. */
export function Snippet({ block }: { block: { path: string; fileId: string; language: string | null; start: number; lines: string[] } }) {
  const [colors, setColors] = useState<Token[][] | null>(null)
  const code = block.lines.join('\n')
  useEffect(() => {
    let current = true
    if (block.language)
      import('./highlight').then(({ highlight }) => current && setColors(highlight(code, block.language!)), () => {}) // plain text is fine
    return () => {
      current = false
    }
  }, [code, block.language])
  return (
    <figure className="snippet fresh">
      <figcaption>
        <Link className="mono" to={lineLink(block.fileId, block.start, block.start + block.lines.length - 1)}>{block.path}:{block.start}</Link>
        <CopyButton text={code} label="Copy the code" />
      </figcaption>
      <div className="source small">
        {block.lines.map((line, i) => (
          <div key={i} className="line">
            <span className="line-number">{block.start + i}</span>
            <code>{line === '' ? ' ' : (colors?.[i]?.map((t, k) => <span key={k} className={t.look}>{t.text}</span>) ?? line)}</code>
          </div>
        ))}
      </div>
    </figure>
  )
}
