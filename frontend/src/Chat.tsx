import { ArrowUp, RotateCcw } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { AiText } from './Ai'
import type { Answer, Chat } from './threads'
import LatticeLoader from './vendor/LatticeLoader'

/** The questions so far with their answers, below the explanation. */
export function Thread<At>({ chat, onAbout, onSend, none, extra }: {
  chat: Chat<At>
  onAbout: (at: At) => void // shows again what a question was about
  onSend: (question: string, at: At, about: string) => void
  none: string // when the code does not have the answer
  extra?: (answer: Answer, at: At) => ReactNode
}) {
  const { turns } = chat
  const last = useRef<HTMLElement>(null)
  const [id, answered] = [turns.at(-1)?.id, !!turns.at(-1)?.answer]
  const [first] = useState(id) // a conversation from before does not move the page
  useEffect(() => {
    if (!id || first === id) return
    last.current?.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  }, [id, first, answered])
  if (!turns.length) return null
  return (
    <section className="flow-thread" aria-label="Your questions" aria-live="polite">
      <h3>Your questions</h3>
      {turns.map((turn, i) => (
        <article key={turn.id} ref={i === turns.length - 1 ? last : undefined}>
          <div className="flow-asked">
            <button className="link-button" onClick={() => onAbout(turn.at)}>{turn.about}</button>
            <p>{turn.question}</p>
          </div>
          {!turn.answer && !turn.error && <LatticeLoader label="Reading the code" pattern="orbit" fontSize={14} cellSize={4} showTimer={false} />}
          {turn.error && (
            <div className="failure" role="alert">
              <p>{turn.error}</p>
              <button className="button small" onClick={() => onSend(turn.question, turn.at, turn.about)}><RotateCcw aria-hidden="true" />Try again</button>
            </div>
          )}
          {turn.answer && (turn.answer.found
            ? <>{extra?.(turn.answer, turn.at)}<AiText answer={turn.answer} stream={i === turns.length - 1 && turn.id !== first} note={false} /></>
            : <p className="muted">{none}</p>)}
          {i === turns.length - 1 && !!turn.answer?.next_questions.length && (
            <div className="row wrap">
              {turn.answer.next_questions.slice(0, 2).map((q) => <button key={q} className="button small" onClick={() => onSend(q.replaceAll('`', ''), turn.at, turn.about)}>{q.replaceAll('`', '')}</button>)}
            </div>
          )}
        </article>
      ))}
    </section>
  )
}

/** The field at the foot of the panel. */
export function Composer({ busy, label, placeholder, starters, onSend, children }: {
  busy: boolean
  label: string
  placeholder: string
  starters: string[]
  onSend: (question: string) => void
  children?: ReactNode
}) {
  const [text, setText] = useState('')
  const send = (question: string) => {
    if (question.trim().length < 2 || busy) return
    onSend(question)
    setText('')
  }
  return (
    <form
      className="flow-composer"
      onSubmit={(event) => {
        event.preventDefault()
        send(text)
      }}
    >
      {starters.length > 0 && (
        <div className="flow-starters">
          {starters.map((q) => <button key={q} type="button" disabled={busy} onClick={() => send(q)}>{q}</button>)}
        </div>
      )}
      <div className="composer">
        <textarea
          rows={1} maxLength={1000} aria-label={label} placeholder={placeholder} value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey) {
              event.preventDefault()
              send(text)
            }
          }}
        />
        <button className="button primary round" aria-label="Ask" disabled={text.trim().length < 2 || busy}><ArrowUp aria-hidden="true" /></button>
      </div>
      {children}
    </form>
  )
}
