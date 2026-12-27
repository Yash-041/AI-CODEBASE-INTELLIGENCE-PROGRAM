import { useQuery } from '@tanstack/react-query'
import { ChevronRight, Code, X } from 'lucide-react'
import { useMemo, useState, type CSSProperties, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { AiExplanation } from './Ai'
import type { Analysis, GraphNode, Impact, ImpactNode, Repository } from './api'
import { CodePicker } from './CodePicker'
import { certainty, count, fileName, lineLink, plural, unresolvedReason, VERBS } from './format'
import { KindIcon } from './icons'
import { impactSummary, toneOf, trail } from './impact'
import ImpactGraph from './ImpactGraph'
import { seen } from './motion'
import { NeedsScan } from './NeedsScan'
import { Failure, Skeleton, Tabs } from './ui'
import { impactQuery, outgoingQuery, symbolQuery, useKeyFiles } from './workspace'
import { Splitter } from './Splitter'
import { usePane } from './usePane'

const CROWDED = 60 // places; above this, files are easier to read

export default function ImpactPage() {
  return <NeedsScan>{(run, repo) => <Analyzer key={run.id} run={run} repo={repo} />}</NeedsScan>
}

function Analyzer({ run, repo }: { run: Analysis; repo: Repository }) {
  const [params, setParams] = useSearchParams()
  const id = params.get('at') ?? ''
  const change = (values: Record<string, string | null>, replace = false) =>
    setParams((old) => {
      const next = new URLSearchParams(old)
      for (const [key, value] of Object.entries(values)) if (value === null) next.delete(key); else next.set(key, value)
      return next
    }, { replace })
  const choose = (at: string) => change({ at, pick: null })
  const depth = Number(params.get('depth') ?? 5)
  const impact = useQuery({ ...impactQuery(id, depth), placeholderData: (old) => (old?.node.id === id ? old : undefined) })
  if (!id) return <Start run={run} repo={repo} onChoose={choose} />
  return (
    <div className="workbench">
      <title>{`Impact${impact.data ? ` of ${impact.data.node.name}` : ''}`}</title>
      <header className="work-head">
        <h1>What happens if I change <span className="mono target">{impact.data?.node.name ?? '…'}</span>?</h1>
        <CodePicker runId={run.id} label="Change something else" placeholder="Check something else" onPick={(hit) => choose(hit.id)} />
      </header>
      {impact.error && <Failure error={impact.error} retry={() => impact.refetch()} />}
      {impact.isPending && <div className="pad"><Skeleton rows={1} height={400} /></div>}
      {impact.data && (
        <Result
          key={id} impact={impact.data} depth={depth} picked={params.get('pick')}
          onDepth={(n) => change({ depth: `${n}` }, true)} onPick={(pick) => change({ pick }, true)} onChoose={choose}
        />
      )}
    </div>
  )
}

function Start({ run, repo, onChoose }: { run: Analysis; repo: Repository; onChoose: (id: string) => void }) {
  const files = useKeyFiles(run.id, 6)
  return (
    <div className="start">
      <title>Impact analyzer</title>
      <h1>What do you want to change?</h1>
      <p className="muted">
        Name a file, function, class or route in <span className="mono">{repo.name}</span>. You will see everything that depends on it,
        how far away it is and which tests to run.
      </p>
      <CodePicker large autoFocus runId={run.id} label="What do you want to change?" placeholder="File, function, class or route" onPick={(hit) => onChoose(hit.id)} />
      {files.length > 0 && (
        <>
          <h2>The most connected files</h2>
          <ul className="choices cascade" ref={seen}>
            {files.map((f) => (
              <li key={f.file_id}>
                <button onClick={() => onChoose(f.file_id)}>
                  <KindIcon kind="file" />
                  <span className="mono"><span className="owner">{f.path.slice(0, f.path.lastIndexOf('/') + 1)}</span>{fileName(f.path)}</span>
                  <span className="muted">{plural(f.links, 'link')}</span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  )
}

function Result({ impact, depth, picked, onDepth, onPick, onChoose }: {
  impact: Impact
  depth: number
  picked: string | null
  onDepth: (depth: number) => void
  onPick: (id: string | null) => void
  onChoose: (id: string) => void
}) {
  const panel = usePane('impact-explanation', 'right')
  const [tests, setTests] = useState(true)
  const [possible, setPossible] = useState(true)
  const [view, setView] = useState<'places' | 'files'>(impact.nodes.length > CROWDED ? 'files' : 'places')
  const nodes = useMemo(
    () => impact.nodes.filter((n) => (tests || !n.test) && (possible || n.certain)),
    [impact, tests, possible],
  )
  const node = impact.nodes.find((n) => n.id === picked) ?? impact.nodes.find((n) => n.file_id === picked)
  return (
    <div className="work-body" {...panel.frame}>
      <section className="stage" aria-label="Impact graph">
        <div className="toolbar">
          <Tabs
            label="Show" value={view} onChange={setView}
            items={[{ value: 'places', text: 'Functions' }, { value: 'files', text: 'Files' }]}
          />
          <label className="check"><input type="checkbox" checked={tests} onChange={() => setTests(!tests)} />Tests</label>
          <label className="check"><input type="checkbox" checked={possible} onChange={() => setPossible(!possible)} />Possible links</label>
          <label className="check">
            Up to
            <select value={depth} onChange={(e) => onDepth(Number(e.target.value))}>
              {[1, 2, 3, 5, 8].map((n) => <option key={n} value={n}>{plural(n, 'step')} away</option>)}
            </select>
          </label>
        </div>
        <ImpactGraph impact={impact} nodes={nodes} grouped={view === 'files'} selected={picked} onSelect={onPick} />
        <ul className="tone-key">
          <li className="tone-source"><i />Your change</li>
          <li className="tone-direct"><i />Uses it directly</li>
          <li className="tone-indirect"><i />Reached through others</li>
          <li className="tone-uncertain"><i />Possible, not certain</li>
        </ul>
      </section>
      <Splitter pane={panel} label="the explanation" />
      <aside className="inspector" aria-label="Explanation">
        {node ? (
          <Place impact={impact} node={node} onClose={() => onPick(null)} onChoose={onChoose} />
        ) : (
          <Summary impact={impact} nodes={nodes} onPick={onPick} />
        )}
      </aside>
    </div>
  )
}

function Summary({ impact, nodes, onPick }: { impact: Impact; nodes: ImpactNode[]; onPick: (id: string) => void }) {
  const relies = useQuery(outgoingQuery(impact.node.id))
  const uses = relies.data?.outgoing.filter((g) => g.type in VERBS).flatMap((g) => g.items.map((i) => ({ ...i, type: g.type }))) ?? []
  const routes = nodes.filter((n) => n.kind === 'route')
  const tests = nodes.filter((n) => n.test)
  const plain = nodes.filter((n) => n.kind !== 'route' && !n.test)
  const files = [...new Map(nodes.map((n) => [n.file_id, n])).values()]
  const group = (title: string, list: ImpactNode[], open = false, note?: string) =>
    list.length > 0 && (
      <Group title={title} total={list.length} open={open} note={note}>
        {list.slice(0, 60).map((n) => <PlaceRow key={n.id} node={n} onClick={() => onPick(n.id)} />)}
        {list.length > 60 && <li className="muted">and {count(list.length - 60)} more</li>}
      </Group>
    )
  return (
    <div className="fresh">
      <p className="lead">{impactSummary(impact, nodes).join(' ')}</p>
      <p className="row wrap where"><SourceLink node={impact.node} /></p>
      {impact.node.kind !== 'external' && <AiExplanation nodeId={impact.node.id} about="impact" label="Explain the risk with AI" />}
      {group('API routes', routes, true)}
      {group('Uses it directly', plain.filter((n) => n.certain && n.distance === 1), true)}
      {group('Reached through others', plain.filter((n) => n.certain && n.distance > 1))}
      {group('Tests to run', tests, tests.length < 8)}
      {group('Possible', plain.filter((n) => !n.certain), false, 'These import an affected file, or the link rests on weaker evidence. Look before you rule them out.')}
      {impact.unlinked_total > 0 && (
        <Group title="Same name, not linked" total={impact.unlinked_total} note="The source does not say what these calls mean. Some may be yours.">
          {impact.unlinked.map((u, i) => (
            <li key={i}><Link className="place" to={lineLink(u.file_id, u.line)}><Code aria-hidden="true" /><span className="mono">{u.callee}</span>
              <span className="muted">{u.path}:{u.line}</span></Link></li>
          ))}
        </Group>
      )}
      {files.length > 0 && (
        <Group title="Files to review" total={files.length}>
          {files.map((n) => (
            <li key={n.id}><Link className="place" to={`/files/${n.file_id}`}><KindIcon kind="file" />
              <span className="mono">{fileName(n.path ?? '')}</span><span className="muted">{n.path}</span></Link></li>
          ))}
        </Group>
      )}
      {uses.length > 0 && (
        <Group title="What it relies on" total={uses.length} note="Your change does not affect these, but it has to keep fitting them.">
          {uses.slice(0, 40).map((u) => (
            <li key={`${u.type} ${u.node.id}`}>
              {u.node.file_id
                ? <Link className="place" to={nodeLink(u.node)}><KindIcon kind={u.node.kind} /><span className="mono">{u.node.name}</span><span className="muted">{u.node.path}</span></Link>
                : <span className="place"><KindIcon kind={u.node.kind} /><span className="mono">{u.node.name}</span><span className="muted">outside package</span></span>}
            </li>
          ))}
        </Group>
      )}
    </div>
  )
}

function Group({ title, total, note, open, children }: { title: string; total: number; note?: string; open?: boolean; children: ReactNode }) {
  return (
    <details className="group" open={open}>
      <summary><ChevronRight aria-hidden="true" />{title}<span className="muted num">{count(total)}</span></summary>
      {note && <p className="muted">{note}</p>}
      <ul>{children}</ul>
    </details>
  )
}

const nodeLink = (n: GraphNode) =>
  n.kind !== 'file' && n.start_line ? lineLink(n.file_id!, n.start_line, n.end_line ?? undefined) : `/files/${n.file_id}`

const PlaceRow = ({ node, onClick }: { node: ImpactNode; onClick: () => void }) => (
  <li>
    <button className={`place tone-${toneOf(node)}`} onClick={onClick}>
      <KindIcon kind={node.kind} />
      <span className="mono">{node.kind === 'file' ? fileName(node.name) : node.name}</span>
      <span className="muted">{node.path}</span>
      <span className="far num" aria-label={plural(node.distance, 'step')}>{node.distance}</span>
    </button>
  </li>
)

const SourceLink = ({ node }: { node: GraphNode }) =>
  node.file_id ? (
    <Link className="button small" to={nodeLink(node)}><Code aria-hidden="true" />Open the source</Link>
  ) : null

/** Why one place is affected, told link by link. */
function Place({ impact, node, onClose, onChoose }: {
  impact: Impact
  node: ImpactNode
  onClose: () => void
  onChoose: (id: string) => void
}) {
  const way = trail(impact.nodes, node.id)
  const isSymbol = !['file', 'route'].includes(node.kind)
  const detail = useQuery({ ...symbolQuery(node.id), enabled: isSymbol })
  return (
    <div className="fresh" key={node.id}>
      <div className="inspector-head">
        <h2 className="mono">{node.kind === 'file' ? fileName(node.name) : node.name}</h2>
        <button className="icon-button" aria-label="Back to the summary" onClick={onClose}><X aria-hidden="true" /></button>
      </div>
      <p className="muted">
        {node.kind}{node.test && ' in a test'}, {plural(node.distance, 'step')} from the change{!node.certain && ', possible'}
      </p>
      {detail.data && <pre className="signature">{detail.data.signature}</pre>}
      {detail.data?.docstring && <p>{detail.data.docstring}</p>}
      <h3>Why it is affected</h3>
      <ol className="trail">
        <li className="tone-source" style={{ '--at': 0 } as CSSProperties}><span className="far">0</span><span>You change <span className="mono">{impact.node.name}</span></span></li>
        {way.map((n, i) => (
          <li key={n.id} className={`tone-${toneOf(n)}`} style={{ '--at': Math.min(i + 1, 8) } as CSSProperties}>
            <span className="far num">{n.distance}</span>
            <span>
              <span className="mono">{n.kind === 'file' ? fileName(n.name) : n.name}</span> {VERBS[n.type] ?? 'uses'}{' '}
              {i === 0 ? 'it' : <span className="mono">{way[i - 1].kind === 'file' ? fileName(way[i - 1].name) : way[i - 1].name}</span>}
              {n.file_id && <Link className="mono block" to={lineLink(n.file_id, n.line)}>{n.path}:{n.line}</Link>}
              {certainty(n.confidence) && <span className="muted">{certainty(n.confidence)}, not certain</span>}
            </span>
          </li>
        ))}
      </ol>
      {!node.certain && (
        <p className="muted">Possible, because somewhere on the way a whole file is imported and the scan cannot tell which part of it is used.</p>
      )}
      {!!detail.data?.calls.some((c) => c.resolution === 'unresolved') && (
        <p className="muted">
          {plural(detail.data.calls.filter((c) => c.resolution === 'unresolved').length, 'call')} inside it could not be followed, such as{' '}
          <span className="mono">{detail.data.calls.find((c) => c.resolution === 'unresolved')!.callee}</span>{' '}
          ({unresolvedReason(detail.data.calls.find((c) => c.resolution === 'unresolved')!.detail)}).
        </p>
      )}
      <p className="row wrap">
        <SourceLink node={node} />
        <button className="button small" onClick={() => onChoose(node.id)}>Check a change to this instead</button>
      </p>
    </div>
  )
}
