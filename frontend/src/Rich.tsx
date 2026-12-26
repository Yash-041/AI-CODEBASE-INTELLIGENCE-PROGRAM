import { Link } from 'react-router-dom'

/** Text with names of code in it, which can lead to their source. */
export type Piece = string | { code: string; to?: string }
export type Line = Piece[]

export function Pieces({ line, from = 0, stream }: { line: Line; from?: number; stream?: boolean }) {
  let at = from
  const word = (content: React.ReactNode, key: string) =>
    stream ? <span key={key} className="word" style={{ animationDelay: `${Math.min(at++ * 22, 1800)}ms` }}>{content}</span> : content
  return line.map((piece, i) =>
    typeof piece === 'string'
      ? stream
        ? piece.split(/(?<=\s)/).map((text, k) => word(text, `${i} ${k}`))
        : piece
      : word(
          piece.to ? <Link key={i} className="mono" to={piece.to}>{piece.code}</Link> : <span key={i} className="mono code-name">{piece.code}</span>,
          `${i}`,
        ),
  )
}

export const Rich = ({ lines }: { lines: Line[] }) =>
  lines.map((line, i) => <p key={i} className="rich"><Pieces line={line} /></p>)
