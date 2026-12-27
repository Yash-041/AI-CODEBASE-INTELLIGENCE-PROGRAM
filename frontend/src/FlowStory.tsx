import { useQuery } from '@tanstack/react-query'
import { Maximize2, Minimize2, PanelRightClose, PanelRightOpen, Sparkle } from 'lucide-react'
import { Fragment, useEffect, useMemo, useRef, useState, type CSSProperties, type RefObject } from 'react'
import { Link } from 'react-router-dom'
import { api, type Place, type Walkthrough, type WalkStep } from './api'
import type { Role } from './flowScene'
import { Composer, Thread } from './Chat'
import { useChat, useTalkAbout } from './threads'
import { AiText } from './Ai'
import { fileName, lineLink, pieces, plural, routePath } from './format'
import { Pieces } from './Rich'
import { Scene, type Figure } from './Scene'
import { Snippet } from './Snippet'
import { calm, PARTS, pause, useTour } from './tour'
import { TourBar, TourButtons } from './TourBar'
import { Empty, Failure } from './ui'
import LatticeLoader from './vendor/LatticeLoader'
import { aiQuery, fileQuery, routesQuery } from './workspace'
import { Splitter } from './Splitter'
import { usePane } from './usePane'

/** A question about a feature, whose answer is a flow. Hidden while no AI model is connected. */
export function AskFlow({ asked, onAsk }: { asked: string; onAsk: (question: string) => void }) {
  const ai = useQuery(aiQuery).data
  const [text, setText] = useState(asked)
  if (!ai?.enabled) return null
  return (
    <form
      className="ask-flow"
      onSubmit={(event) => {
        event.preventDefault()
        if (text.trim().length > 1) onAsk(text.trim())
      }}
    >
      <label htmlFor="ask-flow">Ask how a feature works</label>
      <textarea
        id="ask-flow" rows={2} maxLength={500} placeholder="How does login work, from click to result?" value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && !event.shiftKey) {
            event.preventDefault()
            event.currentTarget.form!.requestSubmit()
          }
        }}
      />
      <button className="button primary small" disabled={text.trim().length < 2}><Sparkle aria-hidden="true" />Show the flow</button>
      <p className="muted">Your question and the matching code go to {ai.host}.</p>
    </form>
  )
}

export function FlowStory({ runId, question, onAsk }: { runId: string; question: string; onAsk: (question: string) => void }) {
  const answer = useQuery({
    queryKey: ['walkthrough', runId, question], queryFn: () => api.walkthrough(runId, question), staleTime: Infinity, gcTime: Infinity, retry: false,
    refetchOnWindowFocus: false, refetchOnReconnect: false,
  })
  if (answer.isFetching)
    return <div className="story-wait"><LatticeLoader label="Following the code" pattern="orbit" fontSize={15} cellSize={5} showTimer={false} /></div>
  if (answer.error) return <div className="pad"><Failure error={answer.error} retry={() => answer.refetch()} /></div>
  if (!answer.data?.found)
    return (
      <Empty icon={Sparkle} title="No such flow was found in this repository">
        Try the name that the code uses for it, or pick an API route on the left.
        <Suggestions list={answer.data?.next_questions ?? []} onAsk={onAsk} />
      </Empty>
    )
  return <Player key={question} runId={runId} question={question} story={answer.data} onAsk={onAsk} />
}

const Suggestions = ({ list, onAsk }: { list: string[]; onAsk: (question: string) => void }) =>
  list.length > 0 && (
    <span className="row wrap story-next">
      {list.map((q) => <button key={q} className="button small" onClick={() => onAsk(q.replaceAll('`', ''))}>{q.replaceAll('`', '')}</button>)}
    </span>
  )

/** The explanation and the diagram on the full screen. */
function useFullScreen(body: RefObject<HTMLDivElement | null>) {
  const [full, setFull] = useState(false)
  useEffect(() => {
    const changed = () => setFull(document.fullscreenElement !== null && document.fullscreenElement === body.current)
    document.addEventListener('fullscreenchange', changed)
    return () => document.removeEventListener('fullscreenchange', changed)
  }, [body])
  return [full, () => void (full ? document.exitFullscreen() : body.current!.requestFullscreen()).catch(() => {})] as const
}

const STARTERS = [
  ['Explain this step in simpler words', 'What happens if this step fails?', 'Why is it done this way?'],
  ['Ye step aasan shabdon mein samjhao', 'Agar ye step fail ho jaye toh kya hoga?', 'Ye aise kyu kiya gaya hai?'],
]

function Player({ runId, question, story, onAsk }: { runId: string; question: string; story: Walkthrough; onAsk: (question: string) => void }) {
  const { steps } = story
  const cast = useMemo(() => castOf(steps), [steps])
  const tour = useTour(`${runId} ${question}`, useMemo(() => steps.map((step) => pause(step.text)), [steps]), !calm())
  const { at, playing, go, toggle } = tour
  const body = useRef<HTMLDivElement>(null)
  const panel = usePane('flow-panel', 'right', { under: true })
  const [full, toggleFull] = useFullScreen(body)
  const chat = useChat<number>(`${runId} ${question}`, (text, step, history) =>
    api.flowQuestion(runId, { question: text, at: step, history, steps: steps.map(({ file_id, start, end }) => ({ file_id, start, end })) }))
  const talk = useTalkAbout(runId, question)
  const hinglish = /\b(hai|hain|karta|hota)\b/i.test(story.summary)
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      if ((event.target as HTMLElement).closest('input, select, textarea, dialog, [role="separator"]')) return
      if (event.key === ' ' && !(event.target as HTMLElement).closest('button, a, .react-flow__node')) toggle()
      else if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') go(at + (event.key === 'ArrowRight' ? 1 : -1))
      else return
      event.preventDefault()
    }
    addEventListener('keydown', keys, true)
    return () => removeEventListener('keydown', keys, true)
  }, [go, toggle, at])
  // A step whose function answers a route is known by that route.
  const routes = useQuery(routesQuery(runId)).data?.items
  const routeOf = (step: WalkStep) => {
    const route = step.place === 'server' && routes?.find((r) => r.handler === step.name && r.file_path === step.path)
    return route ? `${route.method} ${routePath(route)}` : null
  }
  const callOf = (step: WalkStep) => routeOf(step) ?? step.call ?? (step.kind === 'file' ? fileName(step.name) : `${step.name}()`)

  return (
    <div className="work-body story" ref={body} {...panel.frame}>
      <section className="stage" aria-label="Flow told by the AI">
        <div className="toolbar">
          <h2>{story.title}</h2>
          <span className="grow" />
          <TourButtons tour={tour} keys />
          <span className="row">
            <button className="icon-button" aria-label="Explanation" aria-pressed={panel.open} title={panel.open ? 'Hide the explanation' : 'Show the explanation'} onClick={() => panel.toggle(!panel.open)}>
              {panel.open ? <PanelRightClose aria-hidden="true" /> : <PanelRightOpen aria-hidden="true" />}
            </button>
            <button className="icon-button" aria-label="Full screen" aria-pressed={full} title={full ? 'Leave full screen' : 'Full screen'} onClick={toggleFull}>
              {full ? <Minimize2 aria-hidden="true" /> : <Maximize2 aria-hidden="true" />}
            </button>
          </span>
        </div>
        <TourBar tour={tour} steps={steps.map((step, i) => ({ title: step.title, colour: cast[i].colour }))} label="Steps of the flow" />
        <Scene figures={figuresOf(steps, cast, at, tour.seen, callOf, go)} label="Steps shown so far" />
      </section>
      <Splitter pane={panel} label="the explanation" />
      <aside className="inspector talk" aria-label="Explanation">
        <div className="panel-scroll">
          <div aria-live={playing ? 'off' : 'polite'}><StepDetails key={at} steps={steps} at={at} actor={cast[at]} route={routeOf(steps[at])} /></div>
          {talk && (
            <details className="told-before" open>
              <summary>The Assistant’s answer</summary>
              <AiText answer={talk} note={false} />
            </details>
          )}
          <h3>The whole flow</h3>
          <p className="scene-summary">{story.summary}</p>
          {story.caveats.length > 0 && (
            <><h3>Not certain</h3><ul className="notes">{story.caveats.map((c, i) => <li key={i}><Pieces line={pieces(c)} /></li>)}</ul></>
          )}
          {story.next_questions.length > 0 && <><h3>Other flows</h3><Suggestions list={story.next_questions} onAsk={onAsk} /></>}
          <p className="muted ai-note">
            Written by {story.model} from code in this scan. It can misread code, so check the links.
            {story.dropped > 0 && ` ${plural(story.dropped, 'step')} without support in the code ${story.dropped === 1 ? 'was' : 'were'} left out.`}
          </p>
          <Thread
            chat={chat} onAbout={go} onSend={chat.send}
            none="The code of this flow does not answer that. Name a function or a file, or ask it in the Assistant."
          />
        </div>
        <Composer
          busy={chat.busy} label={`Question about step ${at + 1}`} placeholder={`Ask about step ${at + 1} or the flow`}
          starters={chat.turns.length ? [] : STARTERS[hinglish ? 1 : 0]}
          onSend={(text) => {
            tour.stop()
            void chat.send(text, at, `Step ${at + 1}`)
          }}
        />
      </aside>
    </div>
  )
}

/** How the scan backs up that one step leads to another. */
function relation(steps: WalkStep[], i: number): string {
  const { link, name } = steps[i]
  if (!link) return 'The scan has no direct link from an earlier step to this one, so the order is the AI’s reading.'
  const other = steps[link.step].name
  if (link.verb === 'goes on in') return `${link.step === i - 1 ? 'Still' : 'Back'} in ${name}, as in step ${link.step + 1}.`
  const sentence = link.back ? `${name} ${link.verb} ${other}` : `${other} ${link.verb} ${name}`
  return `In the scan, ${sentence}${link.certain ? '' : ' (possible, not certain)'}.`
}

function StepDetails({ steps, at, actor, route }: { steps: WalkStep[]; at: number; actor: Actor; route: string | null }) {
  const step = steps[at]
  const file = useQuery(fileQuery(step.file_id)).data
  const lines = file?.content?.split('\n').slice(step.start - 1, Math.min(step.end, step.start + 29))
  return (
    <div className="fresh step-details" style={{ '--c': actor.colour } as CSSProperties}>
      <h2><span className="step-number num">{at + 1}</span>{step.title}</h2>
      <p className="rich"><Pieces line={pieces(step.text)} /></p>
      <dl>
        {route && <><dt>Route</dt><dd className="mono">{route}</dd></>}
        <dt>{step.kind === 'file' ? 'File' : 'In'}</dt>
        <dd><Link className="mono" to={lineLink(step.file_id, step.start, step.end)}>{step.kind === 'file' ? fileName(step.name) : step.name}</Link></dd>
        <dt>Receives</dt><dd>{step.receives}</dd>
        <dt>Returns</dt><dd>{step.returns}</dd>
      </dl>
      {lines && <Snippet block={{ path: step.path, fileId: step.file_id, language: file!.language, start: step.start, lines }} />}
      {at > 0 && <p className="muted">{relation(steps, at)}</p>}
    </div>
  )
}

// ---- the picture: the step on show and the step it comes from stand on stage, and earlier steps stay above them

type Actor = { place: Place; name: string; colour: string }
/** A flow within one part of the system is told by its files, because one name on every step says nothing. */
function castOf(steps: WalkStep[]): Actor[] {
  const files = new Set(steps.map((s) => s.path)).size > 1 && new Set(steps.map((s) => s.place)).size === 1
  return steps.map((step) => ({ place: step.place, name: files ? fileName(step.path) : PARTS[step.place][0], colour: PARTS[step.place][1] }))
}
/** The step that leads to this one: as linked in the scan, or else the backend, which starts the work in the other parts. */
function sourceOf(steps: WalkStep[], i: number): number {
  const { link, place } = steps[i]
  // A function that goes on later got its answer from elsewhere in between.
  if (link && !link.back && (link.verb !== 'goes on in' || link.step === i - 1)) return link.step
  if (place === 'server') return i - 1
  const calls = (step: number) => steps.filter((s) => s.link?.step === step && !s.link.back).length
  const servers = steps.slice(0, i).flatMap((s, k) => (s.place === 'server' ? [k] : []))
  return servers.length ? servers.reduce((best, k) => (calls(k) > calls(best) ? k : best)) : i - 1
}

const USER = 'user'
/** The model that the connection to this one starts from. */
const originOf = (steps: WalkStep[], key: string) =>
  key === USER ? null : key !== '0' ? String(sourceOf(steps, Number(key))) : steps[0].place === 'page' ? USER : null
function figuresOf(
  steps: WalkStep[], cast: Actor[], at: number, seen: number, callOf: (step: WalkStep) => string, onPick: (step: number) => void,
): Figure[] {
  const source = originOf(steps, String(at))
  const roleOf = (key: string): Role => (key === String(at) ? 'now' : key === source ? 'source' : 'past')
  const user: Figure = {
    key: USER, model: 'user', name: 'User', number: null, parent: null, colour: '#2563eb', role: roleOf(USER),
    says: 'User, starts the flow', tip: 'The user starts the flow', text: <strong>Uses the app</strong>, onPick: () => onPick(0),
  }
  const shown = steps.slice(0, seen + 1).map((step, i): Figure => ({
    key: String(i), model: cast[i].place, name: cast[i].name, number: i + 1, parent: originOf(steps, String(i)), colour: cast[i].colour,
    role: roleOf(String(i)), says: `Step ${i + 1}, ${cast[i].name}: ${step.title}`, tip: `${i + 1}. ${step.title}`, onPick: () => onPick(i),
    text: (
      <>
        <strong>{step.title}</strong>
        <code>{callOf(step).split(/(?=\/)/).map((part, k) => <Fragment key={k}><wbr />{part}</Fragment>)}</code>
      </>
    ),
  }))
  return steps[0].place === 'page' ? [user, ...shown] : shown
}
