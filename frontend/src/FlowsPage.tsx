import { useQueries, useQuery } from '@tanstack/react-query'
import { ArrowLeft, ArrowRight, Code, Radar, Route as RouteIcon, X } from 'lucide-react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import type { Analysis, RouteHit } from './api'
import { CodePicker } from './CodePicker'
import { AskFlow, FlowStory } from './FlowStory'
import { flowGraph, follow, type FlowStep } from './flow'
import { count, fileName, lineLink, listing, plural, routePath, unresolvedReason, VERBS } from './format'
import { GraphCanvas } from './GraphCanvas'
import { useKept } from './kept'
import { NeedsScan } from './NeedsScan'
import { Empty, Failure, Skeleton } from './ui'
import { dependentsQuery, outgoingQuery, routesQuery, symbolQuery } from './workspace'
import { Splitter } from './Splitter'
import { usePane } from './usePane'

export default function FlowsPage() {
  return <NeedsScan>{(run, _repo, to) => <Flows key={run.id} run={run} to={to} />}</NeedsScan>
}

type To = (section?: string, query?: string) => string

function Flows({ run, to }: { run: Analysis; to: To }) {
  const [params, setParams] = useSearchParams()
  const routes = useQuery(routesQuery(run.id))
  const [filter, setFilter] = useState('')
  const list = usePane('flow-list', 'left', { least: 200 })
  const start = params.get('start') ?? routes.data?.items.find((r) => r.handler_id)?.id ?? routes.data?.items[0]?.id ?? ''
  const choose = (id: string) =>
    setParams((old) => {
      const next = new URLSearchParams(old)
      next.set('start', id)
      next.delete('ask')
      return next
    })
  const asked = params.get('ask') ?? ''
  const ask = (question: string) =>
    setParams((old) => {
      const next = new URLSearchParams(old)
      next.set('ask', question)
      return next
    })
  const words = filter.trim().toLowerCase()
  const shown = (routes.data?.items ?? []).filter((r) => `${r.method} ${routePath(r)} ${r.handler}`.toLowerCase().includes(words))
  return (
    <div className="workbench with-list" {...list.frame}>
      <title>Execution flows</title>
      <aside className="list-pane" aria-label="Where a flow starts">
        <div className="pane-head">
          <h1>Execution flows</h1>
          <AskFlow key={asked} asked={asked} onAsk={ask} />
          <CodePicker runId={run.id} label="Start from any function" placeholder="Start from any function" onPick={(hit) => choose(hit.id)} />
        </div>
        {routes.isPending && <Skeleton rows={6} />}
        {routes.error && <Failure error={routes.error} />}
        {!!routes.data?.items.length && (
          <>
            <div className="pane-sub"><h2>API routes</h2><span className="muted num">{count(routes.data.total)}</span></div>
            {routes.data.items.length > 8 && (
              <input className="slim" aria-label="Filter the routes" placeholder="Filter" value={filter} onChange={(e) => setFilter(e.target.value)} />
            )}
            <ul className="route-list">
              {shown.map((r) => <RouteRow key={r.id} route={r} current={!asked && r.id === start} onClick={() => choose(r.id)} />)}
              {!shown.length && <li className="muted pad">No route matches</li>}
            </ul>
            {routes.data.total > routes.data.items.length && <p className="muted pad">The first {count(routes.data.items.length)} are listed. Search finds the rest.</p>}
          </>
        )}
        {routes.data?.items.length === 0 && (
          <p className="muted pad">This repository declares no API routes that the scan knows. Pick a function above to follow it.</p>
        )}
      </aside>
      <Splitter pane={list} label="the list" />
      {asked ? <FlowStory key={asked} runId={run.id} question={asked} onAsk={ask} />
        : start ? <Flow key={start} id={start} to={to} onStart={choose} />
        : routes.data && <Empty icon={RouteIcon} title="Pick where to start">Search for a function on the left. Its calls are followed in the order they are written.</Empty>}
    </div>
  )
}

const RouteRow = ({ route, current, onClick }: { route: RouteHit; current: boolean; onClick: () => void }) => (
  <li>
    <button aria-current={current || undefined} onClick={onClick}>
      <span className="method">{route.method}</span>
      <span className="mono">{routePath(route)}</span>
      <span className="muted">{route.handler}</span>
    </button>
  </li>
)

function Flow({ id, to, onStart }: { id: string; to: To; onStart: (id: string) => void }) {
  const [{ toggled, picked }, change] = useKept(`flow ${id}`, () => ({ toggled: new Map<string, boolean>(), picked: null as string | null }))
  const setPicked = useCallback((key: string | null) => change((old) => ({ ...old, picked: key })), [change])
  const panel = usePane('flow-panel', 'right', { under: true })
  const before = useQuery(dependentsQuery(id))
  const after = useQuery(outgoingQuery(id))
  const start = before.data?.node
  const handler = after.data?.outgoing.find((g) => g.type === 'ROUTES_TO')?.items[0]?.node
  const callers = useMemo(
    () => (before.data?.incoming ?? []).filter((g) => g.type in VERBS && g.type !== 'IMPORTS')
      .flatMap((g) => g.items.map((i) => ({ ...i, type: g.type }))),
    [before.data],
  )

  // Loading a function can reveal more functions to load, so the list grows until nothing is missing.
  const [wanted, setWanted] = useState<string[]>([])
  const details = useQueries({ queries: wanted.map(symbolQuery), combine: (all) => ({ data: all.map((q) => q.data), busy: all.some((q) => q.isPending) }) })
  const links = useQueries({ queries: wanted.map(outgoingQuery), combine: (all) => all.map((q) => q.data) })
  const flow = useMemo(() => {
    if (!start || !after.data) return null
    const symbols = new Map(details.data.flatMap((d) => (d ? [[d.id, d] as const] : [])))
    const sure = new Map(links.flatMap((l) => (l ? l.outgoing.flatMap((g) => g.items.map((i) => [`${l.node.id} ${i.node.id}`, i.confidence] as const)) : [])))
    return follow({
      start, handler, before: callers, toggled,
      symbol: (key) => symbols.get(key), certainty: (from, target) => sure.get(`${from} ${target}`) ?? 1,
    })
  }, [start, after.data, handler, callers, toggled, details.data, links])
  const missing = flow?.wanted.join() ?? ''
  if (missing !== wanted.join()) setWanted(missing ? missing.split(',') : [])

  const graph = useMemo(() => (flow ? flowGraph(flow.steps) : null), [flow])
  const step = flow?.steps.find((s) => s.key === picked)
  const lit = useMemo(() => {
    if (!flow || !step) return null
    const way = new Set(['start', step.key])
    for (let at: FlowStep | undefined = step; at; at = flow.steps.find((s) => s.key === at!.parent)) way.add(at.key)
    for (const s of flow.steps) if (s.parent === step.key) way.add(s.key)
    return way
  }, [flow, step])
  const walk = useMemo(() => flow?.steps.filter((s) => s.number) ?? [], [flow])
  const move = useCallback((by: number) => {
    const at = walk.findIndex((s) => s.key === picked)
    const next = walk[at < 0 ? 0 : at + by]
    if (next) setPicked(next.key)
  }, [walk, picked, setPicked])
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      if ((event.target as HTMLElement).closest('input, select, textarea, dialog, [role="separator"]')) return
      if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
        event.preventDefault()
        move(event.key === 'ArrowRight' ? 1 : -1)
      } else if (event.key === 'Escape') setPicked(null)
    }
    addEventListener('keydown', keys, true)
    return () => removeEventListener('keydown', keys, true)
  }, [move, setPicked])

  const error = before.error ?? after.error
  if (error) return <div className="pad"><Failure error={error} /></div>
  if (!flow || !graph || !start) return <div className="pad"><Skeleton rows={1} height={400} /></div>
  const at = walk.findIndex((s) => s.key === picked)
  return (
    <div className="work-body" {...panel.frame}>
      <section className="stage" aria-label="Flow">
        <div className="toolbar">
          <h2 className="mono">{start.name}</h2>
          <span className="grow" />
          {details.busy && <span className="muted" role="status">Following calls</span>}
          <button className="icon-button" aria-label="Previous step" disabled={at <= 0} onClick={() => move(-1)}><ArrowLeft aria-hidden="true" /></button>
          <span className="muted num">{at < 0 ? plural(walk.length, 'step') : `${at + 1} of ${walk.length}`}</span>
          <button className="icon-button" aria-label="Next step" disabled={at === walk.length - 1} onClick={() => move(1)}><ArrowRight aria-hidden="true" /></button>
        </div>
        <GraphCanvas
          {...graph} label={`Execution flow of ${start.name}`} selected={picked} lit={lit} onSelect={setPicked}
          onToggle={(key) => change((old) => ({ ...old, toggled: new Map(old.toggled).set(key, !flow.steps.find((s) => s.key === key)?.open) }))}
        />
        <ul className="tone-key">
          <li className="tone-source"><i />Start</li>
          <li className="tone-indirect"><i />Comes before</li>
          <li className="tone-direct"><i />Called, in this order</li>
          <li className="tone-uncertain"><i />Inferred or not followed</li>
          <li className="tone-outside"><i />Outside package</li>
        </ul>
      </section>
      <Splitter pane={panel} label="the explanation" />
      <aside className="inspector" aria-label="Step" aria-live="polite">
        {step ? <StepPanel key={step.key} step={step} flow={flow.steps} to={to} onClose={() => setPicked(null)} onStart={onStart} />
          : <FlowSummary flow={flow.steps} />}
      </aside>
    </div>
  )
}

function FlowSummary({ flow }: { flow: FlowStep[] }) {
  const root = flow.find((s) => s.key === 'start')!
  const main = flow.find((s) => s.key === 'start > handler') ?? root
  const next = flow.filter((s) => s.parent === main.key && s.node && s.tone === 'direct')
  const passed = flow.filter((s) => s.parent === main.key && s.word === 'passes on')
  const before = flow.filter((s) => s.key.startsWith('before'))
  const lost = flow.filter((s) => s.kind === 'lost').reduce((sum, s) => sum + (s.lost?.length ?? 0), 0)
  return (
    <div className="fresh">
      <h2>In short</h2>
      <p className="lead">
        {root !== main && <><span className="mono">{root.name}</span> is handled by <span className="mono">{main.name}</span>. </>}
        {before.length > 0 && <>It is reached from <span className="mono">{listing(before.map((s) => s.name), 3)}</span>. </>}
        {next.length
          ? <>{root === main ? <span className="mono">{main.name}</span> : 'It'} calls {next.length === 1 ? '' : 'in this order '}<span className="mono">{listing(next.map((s) => s.name), 6)}</span>.</>
          : <>No calls to other code in this repository were found in it.</>}
        {passed.length > 0 && <> It also passes on <span className="mono">{listing(passed.map((s) => s.name), 3)}</span>, which something else may call.</>}
      </p>
      <h3>How to read it</h3>
      <ul className="notes">
        <li>Steps run from left to right, and from top to bottom in the order the calls are written</li>
        <li>Press + on a step to follow it deeper, or use the arrow keys to walk through</li>
        <li>Branches and loops are not worked out, so not every step runs every time</li>
        {lost > 0 && <li>{plural(lost, 'call')} could not be followed, because the source alone does not say what they mean</li>}
      </ul>
    </div>
  )
}

function StepPanel({ step, flow, to, onClose, onStart }: {
  step: FlowStep
  flow: FlowStep[]
  to: To
  onClose: () => void
  onStart: (id: string) => void
}) {
  const { node } = step
  const isSymbol = !!node && !['route', 'file'].includes(node.kind)
  const detail = useQuery({ ...symbolQuery(node?.id ?? ''), enabled: isSymbol })
  const parent = flow.find((s) => s.key === step.parent)
  const from = step.key.startsWith('before') ? undefined : parent
  return (
    <div className="fresh">
      <div className="inspector-head">
        <h2 className="mono">{step.name}</h2>
        <button className="icon-button" aria-label="Back to the summary" onClick={onClose}><X aria-hidden="true" /></button>
      </div>
      {node?.path && <p><Link className="mono" to={node.start_line ? lineLink(node.file_id!, node.start_line, node.end_line ?? undefined) : `/files/${node.file_id}`}>{node.path}{node.start_line && `:${node.start_line}`}</Link></p>}
      {detail.data && <pre className="signature">{detail.data.signature}</pre>}
      {detail.data?.docstring && <p>{detail.data.docstring}</p>}
      {from?.node?.file_id && step.line && (
        <p className="dim">
          {step.word === 'passes on' ? 'Passed on, not called, by ' : 'Called by '}<span className="mono">{from.name}</span> in{' '}
          <Link className="mono" to={lineLink(from.node.file_id, step.line)}>line {step.line}</Link>
        </p>
      )}
      {step.word === 'passes on' && <p className="muted">Something else, often a framework, decides whether and when it runs.</p>}
      {step.word === 'possible' && <p className="muted">This link rests on weaker evidence, so check the line before you rely on it.</p>}
      {step.repeats && <p className="muted">This function is already on the way here, so it calls itself, directly or through others.</p>}
      {step.lost && (
        <>
          <h3>{step.kind === 'external' ? 'Calls to packages' : 'Not followed'}</h3>
          <ul className="facts">
            {step.lost.map((call, i) => (
              <li key={i}>
                {from?.node?.file_id ? <Link className="mono" to={lineLink(from.node.file_id, call.line)}>{call.callee}</Link> : <span className="mono">{call.callee}</span>}{' '}
                <span className="muted">{step.kind === 'external' ? call.detail : unresolvedReason(call.detail)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {node && (
        <p className="row wrap">
          <Link className="button small" to={node.start_line ? lineLink(node.file_id!, node.start_line, node.end_line ?? undefined) : `/files/${node.file_id}`}><Code aria-hidden="true" />Open the source</Link>
          <Link className="button small" to={to('impact', `at=${node.id}`)}><Radar aria-hidden="true" />Check impact</Link>
          {step.key !== 'start' && <button className="button small" onClick={() => onStart(node.id)}>Start here</button>}
        </p>
      )}
      {node && detail.data && <p className="muted">{fileName(node.path ?? '')}, {plural(detail.data.end_line - detail.data.start_line + 1, 'line')}, {plural(detail.data.calls.length, 'call')}</p>}
    </div>
  )
}
