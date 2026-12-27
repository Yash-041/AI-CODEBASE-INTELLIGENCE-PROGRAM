import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Sparkle } from 'lucide-react'
import { useMemo, type CSSProperties } from 'react'
import { Link } from 'react-router-dom'
import { api, type Analysis, type SystemPart, type SystemView } from './api'
import { count, fileName, pieces, plural } from './format'
import { seen } from './motion'
import { Pieces } from './Rich'
import { Scene, type Figure } from './Scene'
import { PARTS, pause, useTour } from './tour'
import { TourBar, TourButtons } from './TourBar'
import { BusyButton, Failure, Skeleton } from './ui'
import { aiQuery, systemQuery } from './workspace'
import { Splitter } from './Splitter'
import { usePane } from './usePane'

type To = (section?: string, query?: string) => string
const USER = 'user'
const [BLUE] = [PARTS.page[1]]

/** What the system is for, its parts in one picture with a guided tour, and its main features. */
export function SystemMap({ run, to }: { run: Analysis; to: To }) {
  const system = useQuery(systemQuery(run.id))
  const client = useQueryClient()
  const write = useMutation({
    mutationFn: () => api.explainSystem(run.id),
    onSuccess: (view) => client.setQueryData(systemQuery(run.id).queryKey, view),
  })
  if (system.isPending) return <Skeleton rows={1} height={460} />
  if (system.error) return <Failure error={system.error} />
  const view = system.data
  if (!view.parts.length) return <p className="muted">This scan found no code that a picture of the system can show.</p>
  const { story } = view
  return (
    <>
      {story && <p className="purpose fresh">{story.purpose}</p>}
      <Picture runId={run.id} view={view} to={to} ask={<Ask write={write} empty={!!write.data && !write.data.story} />} />
      {!!story?.features.length && (
        <section className="features fresh">
          <div className="section-head"><h2>What it can do</h2><span className="muted">Pick one and the AI follows it through the code</span></div>
          <ul className="cascade" ref={seen}>
            {story.features.map((f) => (
              <li key={f.question}>
                <Link to={to('flows', `ask=${encodeURIComponent(f.question)}`)}>
                  <strong>{f.title}<ArrowRight aria-hidden="true" /></strong>
                  <span className="dim">{f.text}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}

function Ask({ write, empty }: { write: { mutate: () => void; isPending: boolean; error: Error | null }; empty: boolean }) {
  const ai = useQuery(aiQuery).data
  if (!ai?.enabled) return null
  return (
    <div className="ai">
      <BusyButton className="primary small" busy={write.isPending} onClick={() => write.mutate()}><Sparkle aria-hidden="true" />Explain this system</BusyButton>
      {write.error ? <Failure error={write.error} />
        : <p className="muted">{empty ? 'The AI could not explain it from what it was shown. ' : 'Tells what each part does and lists the main features. '}
          The README, names of files and routes, and the first lines of some files go to {ai.host}.</p>}
    </div>
  )
}

/** The parts in the order of the tour: each after the one that leads to it. A second way to a part is told in the panel. */
function wayThrough({ parts, links }: SystemView) {
  const parent = new Map<string, string | null>()
  const order: SystemPart[] = []
  const visit = (starts: SystemPart[], from: string | null) => {
    const queue = starts.filter((p) => !parent.has(p.key))
    queue.forEach((p) => parent.set(p.key, from))
    for (const part of queue) {
      order.push(part)
      for (const link of links) {
        const next = link.source === part.key && !parent.has(link.target) && parts.find((p) => p.key === link.target)
        if (!next) continue
        parent.set(next.key, part.key)
        queue.push(next)
      }
    }
  }
  const pages = parts.filter((p) => p.model === 'page' && links.some((l) => l.source === p.key))
  visit(pages, USER)
  visit(parts.filter((p) => !links.some((l) => l.target === p.key)), null)
  visit(parts, null)
  return { order, parent, visitor: pages.length > 0 }
}

function Picture({ runId, view, to, ask }: { runId: string; view: SystemView; to: To; ask: React.ReactNode }) {
  const { story } = view
  const { order, parent, visitor } = useMemo(() => wayThrough(view), [view])
  const toldOf = (key: string) => story?.parts.find((p) => p.part === key)
  const times = useMemo(
    () => [4500, ...order.map((p) => pause(story?.parts.find((t) => t.part === p.key)?.text ?? ''))], [order, story],
  )
  const tour = useTour(`system ${runId}`, times, false)
  const panel = usePane('system-explanation', 'right')
  const { at, go } = tour
  const now = at ? order[at - 1] : null
  const figures: Figure[] = order.map((part, i) => {
    const role = toldOf(part.key)?.role ?? (part.files ? plural(part.files, 'file') : PARTS[part.model][0])
    return {
      key: part.key, model: part.model, name: part.name, number: null, parent: parent.get(part.key) ?? null, colour: PARTS[part.model][1],
      role: part === now ? 'now' : 'past', says: `${part.name}: ${role}`, tip: `What ${part.name} does`, text: <><strong>{part.name}</strong><span>{role}</span></>, onPick: () => go(i + 1),
    }
  })
  if (visitor)
    figures.unshift({
      key: USER, model: 'user', name: 'User', number: null, parent: null, colour: BLUE, role: 'past',
      says: 'User, show the whole system', tip: 'The whole system', text: <><strong>User</strong><span>Uses the app</span></>, onPick: () => go(0),
    })
  const steps = [{ title: 'The whole system', colour: BLUE }, ...order.map((p) => ({ title: p.name, colour: PARTS[p.model][1] }))]
  return (
    <section className="panel system" aria-labelledby="system">
      <div className="toolbar">
        <h2 id="system">How the system works</h2>
        <span className="grow" />
        <TourButtons tour={tour} play="Play the tour" />
        <Link className="button small" to={to('architecture')}>Detailed map <ArrowRight aria-hidden="true" /></Link>
      </div>
      <TourBar tour={tour} steps={steps} label="Parts of the system" />
      <div className="system-body" {...panel.frame}>
        <Scene figures={figures} label="Parts of the system" whole />
        <Splitter pane={panel} label="the explanation" rest={380} />
        <aside aria-label="Explanation" aria-live={tour.playing ? 'off' : 'polite'}>
          {now ? <PartDetails key={now.key} part={now} view={view} onPick={(key) => go(order.findIndex((p) => p.key === key) + 1)} />
            : <Whole view={view} order={order} onPick={(i) => go(i + 1)} />}
          {!story && ask}
          {story && (
            <p className="muted ai-note">
              The parts and connections come from the scan. The text is written by {story.model} and can be wrong, so check the files.
              {story.dropped > 0 && ` ${plural(story.dropped, 'statement')} without support in the code ${story.dropped === 1 ? 'was' : 'were'} left out.`}
            </p>
          )}
        </aside>
      </div>
    </section>
  )
}

const nameOf = (view: SystemView, key: string) => view.parts.find((p) => p.key === key)!.name
const whyOf = (view: SystemView, link: SystemView['links'][number]) =>
  view.story?.links.find((l) => l.source === link.source && l.target === link.target)?.text

function Whole({ view, order, onPick }: { view: SystemView; order: SystemPart[]; onPick: (i: number) => void }) {
  return (
    <div className="fresh">
      <h2>The whole system</h2>
      <p className="muted">{plural(order.length, 'part')}. Pick one, or play the tour to go through them in order.</p>
      <ol className="part-list cascade" ref={seen}>
        {order.map((part, i) => (
          <li key={part.key} style={{ '--c': PARTS[part.model][1] } as CSSProperties}>
            <button className="link" onClick={() => onPick(i)}>{part.name}</button>{' '}
            {view.links.filter((l) => l.source === part.key).map((l, k, all) => (
              <span key={l.target}>{k > 0 && (k === all.length - 1 ? ' and ' : ', ')}{l.certain ? '' : 'possibly '}{l.verb} {nameOf(view, l.target)}</span>
            ))}
            {!view.links.some((l) => l.source === part.key) && <span className="muted">{part.files ? 'has no link to another part that the scan could see' : 'runs outside this repository'}</span>}
          </li>
        ))}
      </ol>
      {!!view.story?.caveats.length && (
        <><h3>Not certain</h3><ul className="notes">{view.story.caveats.map((c, i) => <li key={i}><Pieces line={pieces(c)} /></li>)}</ul></>
      )}
    </div>
  )
}

function PartDetails({ part, view, onPick }: { part: SystemPart; view: SystemView; onPick: (key: string) => void }) {
  const told = view.story?.parts.find((p) => p.part === part.key)
  const links = view.links.filter((l) => l.source === part.key || l.target === part.key)
  const named = told?.files.length ? told.files : part.used_in
  return (
    <div className="fresh step-details" style={{ '--c': PARTS[part.model][1] } as CSSProperties}>
      <h2><i className="part-dot" aria-hidden="true" />{part.name}</h2>
      {told ? <p className="rich"><Pieces line={pieces(told.text)} /></p>
        : <p>{part.files ? `${plural(part.files, 'file')}${part.path ? ` in ${part.path}` : ''}.` : 'Runs outside this repository. The code connects to it.'}</p>}
      {links.length > 0 && (
        <>
          <h3>Connections</h3>
          <ul className="part-links">
            {links.map((l) => {
              const out = l.source === part.key
              const other = out ? l.target : l.source
              return (
                <li key={`${l.source} ${l.target} ${l.verb}`}>
                  <span>
                    {out ? <>{l.verb.replace(/^./, (c) => c.toUpperCase())} <button className="link" onClick={() => onPick(other)}>{nameOf(view, other)}</button></>
                      : <><button className="link" onClick={() => onPick(other)}>{nameOf(view, other)}</button> {l.verb} it</>}
                    {!l.certain && <span className="muted"> (possible, not certain)</span>}
                  </span>
                  {whyOf(view, l) && <span className="muted">{whyOf(view, l)}</span>}
                </li>
              )
            })}
          </ul>
        </>
      )}
      {part.modules.length > 0 && (
        <>
          <h3>Inside</h3>
          <ul className="part-inside">
            {part.modules.map((m) => (
              <li key={m.name}><span className="mono">{m.name}/</span><span className="muted">{m.top.slice(0, 3).map((f) => fileName(f.path)).join(', ')}</span><span className="muted num">{count(m.files)}</span></li>
            ))}
          </ul>
        </>
      )}
      {part.packages.length > 0 && <><h3>Built with</h3><p className="mono dim">{part.packages.join(', ')}</p></>}
      {named.length > 0 && (
        <><h3>{told?.files.length ? 'Open the code' : 'Used in'}</h3>
          <ul className="cites">{named.map((f) => <li key={f.file_id}><Link className="mono" to={`/files/${f.file_id}`} title={f.path}>{fileName(f.path)}</Link></li>)}</ul></>
      )}
    </div>
  )
}
