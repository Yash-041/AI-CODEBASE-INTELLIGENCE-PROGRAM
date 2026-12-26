import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowUp, ArrowUpRight, FileCode, Square } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import type { Analysis, Repository } from './api'
import { ask, suggestions, type Block } from './ask'
import type { Token } from './highlight'
import { lineLink } from './format'
import { NeedsScan } from './NeedsScan'
import { Pieces, type Line } from './Rich'
import { CopyButton } from './ui'
import LatticeLoader from './vendor/LatticeLoader'

const EXAMPLES = [
  'Explain the authentication architecture',
  'How does the login process work?',
  'Where is the database connection configured?',
]

interface Turn { id: number; question: string; blocks: Block[]; doing: string | null; follow: string[]; error?: string }
// Conversations stay while the app is open, one for each scan.
const threads = new Map<string, Turn[]>()

export default function AssistantPage() {
  return <NeedsScan>{(run, repo, to) => <Chat key={run.id} run={run} repo={repo} to={to} />}</NeedsScan>
}

function Chat({ run, repo, to }: { run: Analysis; repo: Repository; to: (section?: string, query?: string) => string }) {
  const client = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [turns, setTurns] = useState<Turn[]>(threads.get(run.id) ?? [])
  const [text, setText] = useState('')
  const [picked, setPicked] = useState<number | null>(null)
  const current = useRef(0) // the answer being written; another number stops it
  const end = useRef<HTMLDivElement>(null)
  const ideas = useQuery({ queryKey: ['suggestions', run.id], queryFn: () => suggestions({ client, run }), staleTime: Infinity })
  const busy = turns.at(-1)?.doing != null

  const save = (update: (old: Turn[]) => Turn[]) =>
    setTurns((old) => {
      const next = update(old)
      threads.set(run.id, next)
      return next
    })
  const send = async (question: string) => {
    if (!question.trim() || busy) return
    const id = Date.now()
    current.current = id
    const change = (part: (t: Turn) => Partial<Turn>) => save((old) => old.map((t) => (t.id === id ? { ...t, ...part(t) } : t)))
    save((old) => [...old, { id, question: question.trim(), blocks: [], doing: 'Looking it up', follow: [] }])
    setText('')
    setPicked(null)
    let fileId: string | null = null
    try {
      const [scan, file] = JSON.parse(sessionStorage.getItem('codebase-intelligence:file') ?? '[]')
      if (scan === run.id) fileId = file
    } catch { /* nothing opened yet */ }
    try {
      for await (const { doing, block, follow } of ask(question, { client, run, repo: repo.name, fileId, to })) {
        if (current.current !== id) break
        change((t) => ({ ...(doing && { doing }), ...(block && { blocks: [...t.blocks, block] }), ...(follow && { follow }) }))
      }
    } catch (error) {
      change(() => ({ error: (error as Error).message }))
    }
    change(() => ({ doing: null }))
  }

  // A question can come with the address, from other pages.
  const asked = params.get('q')
  useEffect(() => {
    if (!asked) return
    setParams((old) => {
      const next = new URLSearchParams(old)
      next.delete('q')
      return next
    }, { replace: true })
    void send(asked) // oxlint-disable-line react/set-state-in-effect -- the address starts it
  }, [asked]) // oxlint-disable-line react-hooks/exhaustive-deps -- once for each address
  useEffect(() => () => void (current.current = 0), [])
  const last = turns.at(-1)
  useEffect(() => {
    if (last) end.current?.scrollIntoView({ block: 'end', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
  }, [last])

  const shown = turns.find((t) => t.id === picked) ?? last
  return (
    <div className="workbench">
      <title>Assistant</title>
      <div className="work-body">
        <section className="stage chat" aria-label="Conversation">
          {turns.length > 0 && <h1 className="sr-only">Assistant</h1>}
          <div className="chat-scroll">
            {turns.length === 0 && (
              <div className="start">
                <h1>Ask about <span className="mono">{repo.name}</span></h1>
                <p className="muted">
                  Answers are looked up in the scan: names, calls, imports and routes, each with its line. No AI model is connected yet,
                  so it finds and follows code but does not reason beyond it.
                </p>
                <ul className="choices">
                  {[...(ideas.data ?? []), ...EXAMPLES].map((q) => (
                    <li key={q}><button onClick={() => send(q)}><span>{q}</span><ArrowUpRight aria-hidden="true" /></button></li>
                  ))}
                </ul>
              </div>
            )}
            {turns.map((turn) => (
              <Answer
                key={turn.id} turn={turn} current={turn === shown && turns.length > 1} onPick={() => setPicked(turn.id)}
                onAsk={send} last={turn === last}
              />
            ))}
            <div ref={end} />
          </div>
          <form
            className="composer"
            onSubmit={(event) => {
              event.preventDefault()
              void send(text)
            }}
          >
            <textarea
              rows={1} aria-label="Your question" placeholder="Ask about a file, a function, a route or a topic" value={text} autoFocus
              onChange={(event) => setText(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && !event.shiftKey) {
                  event.preventDefault()
                  void send(text)
                }
              }}
            />
            {busy ? (
              <button
                type="button" className="button primary round" aria-label="Stop"
                onClick={() => {
                  current.current = 0
                  save((old) => old.map((t) => ({ ...t, doing: null })))
                }}
              ><Square aria-hidden="true" /></button>
            ) : (
              <button className="button primary round" aria-label="Ask" disabled={!text.trim()}><ArrowUp aria-hidden="true" /></button>
            )}
          </form>
        </section>
        <aside className="inspector" aria-label="Evidence"><Sources turn={shown} /></aside>
      </div>
    </div>
  )
}

const plain = (blocks: Block[]) =>
  blocks.map((b) => {
    const words = (line: Line) => line.map((p) => (typeof p === 'string' ? p : p.code)).join('')
    if (b.type === 'text') return words(b.line)
    if (b.type === 'list') return b.items.map((i) => `- ${words(i)}`).join('\n')
    if (b.type === 'code') return `${b.path}:${b.start}\n${b.lines.join('\n')}`
    return ''
  }).filter(Boolean).join('\n\n')

function Answer({ turn, current, last, onPick, onAsk }: {
  turn: Turn
  current: boolean
  last: boolean
  onPick: () => void
  onAsk: (q: string) => void
}) {
  // Answers from before are shown at once; only new ones appear word by word.
  const [stream] = useState(turn.doing !== null)
  return (
    <article className="turn" data-current={current} onClick={onPick}>
      <h2>{turn.question}</h2>
      <div className="answer" aria-live={last ? 'polite' : 'off'}>
        {turn.blocks.map((block, i) => <BlockView key={i} block={block} stream={stream} />)}
        {turn.error && <p className="error" role="alert">{turn.error}</p>}
        {turn.doing !== null && <LatticeLoader label={turn.doing} pattern="orbit" fontSize={14} cellSize={4} showTimer={false} />}
      </div>
      {turn.doing === null && (
        <div className="turn-foot fresh">
          {turn.blocks.length > 0 && <CopyButton text={plain(turn.blocks)} label="Copy the answer" />}
          {turn.follow.filter((f, i, all) => all.indexOf(f) === i).slice(0, 3).map((f) => (
            <button
              key={f} className="button small" onClick={(event) => {
                event.stopPropagation()
                onAsk(f.replaceAll('`', ''))
              }}
            >{f.replaceAll('`', '')}</button>
          ))}
        </div>
      )}
    </article>
  )
}

function BlockView({ block, stream }: { block: Block; stream: boolean }) {
  if (block.type === 'text') return <p className="rich"><Pieces line={block.line} stream={stream} /></p>
  if (block.type === 'list')
    return <ul className="answer-list">{block.items.map((line, i) => <li key={i}><Pieces line={line} from={i * 6} stream={stream} /></li>)}</ul>
  if (block.type === 'link') return <p><Link className="button small" to={block.to}>{block.text}<ArrowUpRight aria-hidden="true" /></Link></p>
  return <Snippet block={block} />
}

function Snippet({ block }: { block: Extract<Block, { type: 'code' }> }) {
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

/** Every piece of code that an answer rests on. */
function Sources({ turn }: { turn?: Turn }) {
  const lines = turn?.blocks.flatMap((b) => (b.type === 'text' ? [b.line] : b.type === 'list' ? b.items : [])) ?? []
  const links = new Map(lines.flat().flatMap((p) => (typeof p !== 'string' && p.to?.startsWith('/files/') ? [[p.to, p.code] as const] : [])))
  for (const b of turn?.blocks ?? []) if (b.type === 'code') links.set(lineLink(b.fileId, b.start, b.start + b.lines.length - 1), `${b.path}:${b.start}`)
  return (
    <>
      <h2>Evidence</h2>
      {links.size === 0
        ? <p className="muted">The code that an answer rests on is listed here, so you can check it.</p>
        : (
          <ul className="evidence fresh" key={turn!.id}>
            {[...links].map(([to, code]) => (
              <li key={to}><Link className="place" to={to}><FileCode aria-hidden="true" /><span className="mono">{code}</span>
                <span className="muted">{to.includes('#') ? to.split('#L')[1].replace('-', '–') : ''}</span></Link></li>
            ))}
          </ul>
        )}
    </>
  )
}
