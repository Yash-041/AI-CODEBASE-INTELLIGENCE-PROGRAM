import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Boxes, Code, Radar } from 'lucide-react'
import { useCallback, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, type Analysis, type Layer, type MapEdge, type MapNode } from './api'
import { ArchitectureCanvas, type Selection } from './ArchitectureCanvas'
import { CodePicker } from './CodePicker'
import {
  certainty, count, edgeId, kindText, LAYERS, lineLink, LINK_TYPES, linkLook, linkText, plural, signalText,
} from './format'
import { filter, findPath } from './mapLayout'
import { NeedsScan } from './NeedsScan'
import { Empty, Failure, Skeleton, Tabs } from './ui'

export default function ArchitecturePage() {
  return <NeedsScan>{(run, repo, to) => <><title>{`${repo.name} map`}</title><Explorer key={run.id} run={run} to={to} /></>}</NeedsScan>
}

/** What is open and selected lives in the address, so going back from a file restores the map. */
function useMapState() {
  const [params, setParams] = useSearchParams()
  const change = useCallback(
    (values: Record<string, string[] | string | null>) =>
      setParams(
        (old) => {
          const next = new URLSearchParams(old)
          for (const [key, value] of Object.entries(values)) {
            next.delete(key)
            for (const item of [value].flat()) if (item !== null) next.append(key, item)
          }
          return next
        },
        { replace: true },
      ),
    [setParams],
  )
  const open = params.has('open') ? params.getAll('open').filter(Boolean) : null
  const [first, second] = params.getAll('pick')
  const selection: Selection = second ? { source: first, target: second } : first ? { node: first } : null
  return { open, focus: params.get('focus'), selection, change }
}

type To = (section?: string, query?: string) => string

function Explorer({ run, to }: { run: Analysis; to: To }) {
  const { open, focus, selection, change } = useMapState()
  const [hiddenLayers, setHiddenLayers] = useState<Set<string>>(new Set(['tests']))
  const [hiddenTypes, setHiddenTypes] = useState<Set<string>>(new Set())
  const [minimum, setMinimum] = useState(0)
  const [direction, setDirection] = useState<'both' | 'out' | 'in'>('both')
  const [isolate, setIsolate] = useState(false)
  const [pathTo, setPathTo] = useState('')
  const [start, setStart] = useState(0)
  const [view, setView] = useState<'map' | 'list'>('map')

  const map = useQuery({
    queryKey: ['architecture', run.id, open, focus],
    queryFn: () => api.architecture(run.id, open, focus),
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  })
  const data = map.data

  const { nodes, edges } = useMemo(
    () => filter(data, hiddenLayers, hiddenTypes, minimum),
    [data, hiddenLayers, hiddenTypes, minimum],
  )
  const picked = selection && 'node' in selection ? selection.node : null
  const path = useMemo(
    () => (picked && pathTo ? findPath(edges, picked, pathTo) : null),
    [edges, picked, pathTo],
  )
  const { lit, litEdges } = useMemo(
    () => highlight(nodes, edges, selection, direction, path),
    [nodes, edges, selection, direction, path],
  )
  const shown = useMemo(() => {
    if (!isolate || !lit) return { nodes, edges }
    return { nodes: nodes.filter((n) => lit.has(n.id)), edges: edges.filter((e) => litEdges!.has(edgeId(e))) }
  }, [isolate, lit, litEdges, nodes, edges])

  const select = useCallback(
    (next: Selection) => {
      setPathTo('')
      if (!next) setIsolate(false)
      change({ pick: next === null ? null : 'node' in next ? next.node : [next.source, next.target] })
    },
    [change],
  )
  const toggle = useCallback(
    (id: string) => {
      const now = (data?.nodes ?? []).filter((n) => n.open).map((n) => n.id)
      const next = now.includes(id) ? now.filter((i) => i !== id) : [...now, id]
      setIsolate(false)
      // Opening something else ends the focus on a searched file.
      change({ open: next.length ? next : [''], focus: null, pick: id })
    },
    [data, change],
  )

  if (map.error) return <div className="page"><Failure error={map.error} retry={() => map.refetch()} /></div>
  if (!data) return <div className="pad"><Skeleton rows={1} height={480} /></div>
  const flip = (set: Set<string>, key: string) => {
    const next = new Set(set)
    if (!next.delete(key)) next.add(key)
    return next
  }
  const selected = nodes.find((n) => n.id === picked)
  const link = selection && 'source' in selection ? edges.find((e) => edgeId(e) === edgeId(selection)) : null
  const types = new Set(data.edges.flatMap((e) => Object.keys(e.types)))

  const layers = (Object.keys(LAYERS) as Layer[]).filter((layer) => data.layers[layer])
  return (
    <div className="workbench">
      <div className="work-body">
        <section className="stage" aria-label="Architecture">
          <h1 className="sr-only">Architecture explorer</h1>
          <div className="toolbar">
            <CodePicker
              runId={run.id} label="Find a file, function or route on the map" placeholder="Find on the map"
              onPick={(hit) => {
                setHiddenLayers((old) => new Set([...old].filter((l) => l !== hit.layer)))
                change({ focus: hit.file_id, pick: hit.file_id })
              }}
            />
            <button className="button small" onClick={() => {
              change({ open: null, focus: null, pick: null })
              setStart((n) => n + 1)
            }}>Start view</button>
            <button className="button small" onClick={() => change({ open: [''], focus: null, pick: null })}>Close all</button>
            <span className="grow" />
            {map.isPlaceholderData && <span className="muted" role="status">Opening</span>}
            <Tabs label="View" value={view} onChange={setView} items={[{ value: 'map', text: 'Map' }, { value: 'list', text: 'List' }]} />
          </div>
          {shown.nodes.length === 0 ? (
            <Empty icon={Boxes} title={data.nodes.length ? 'Nothing left to show' : 'No code to draw'}>
              {data.nodes.length
                ? 'Every part is hidden by the filters below. Tick one to bring it back.'
                : 'This scan found no code the map can draw. Notebooks, documents, settings and data files are not on it.'}
            </Empty>
          ) : view === 'map' ? (
            <ArchitectureCanvas
              key={start}
              nodes={shown.nodes}
              edges={shown.edges}
              selection={selection}
              lit={lit}
              litEdges={litEdges}
              center={data.focus}
              onSelect={select}
              onToggle={toggle}
            />
          ) : (
            <div className="list-view"><BoxList nodes={shown.nodes} picked={picked} onSelect={select} onToggle={toggle} /></div>
          )}
          <div className="legend">
            <fieldset>
              <legend>Layers</legend>
              {layers.map((layer) => (
                <label key={layer} className={`check layer-${layer}`}>
                  <input type="checkbox" checked={!hiddenLayers.has(layer)} onChange={() => setHiddenLayers(flip(hiddenLayers, layer))} />
                  <span className="dot" /> {LAYERS[layer]} <span className="muted num">{count(data.layers[layer]!)}</span>
                </label>
              ))}
            </fieldset>
            <fieldset>
              <legend>Links</legend>
              {Object.entries(LINK_TYPES).map(([type, text]) =>
                types.has(type) ? (
                  <label key={type} className="check">
                    <input type="checkbox" checked={!hiddenTypes.has(type)} onChange={() => setHiddenTypes(flip(hiddenTypes, type))} />
                    <span className={`line-sample link-${linkLook({ [type]: 1 })}`} /> {text}
                  </label>
                ) : null,
              )}
              <select aria-label="Certainty" value={minimum} onChange={(e) => setMinimum(Number(e.target.value))}>
                <option value={0}>Any certainty</option>
                <option value={0.75}>Likely or better</option>
                <option value={0.9}>Direct evidence only</option>
              </select>
            </fieldset>
          </div>
        </section>

        <aside className="inspector" aria-label="Details" aria-live="polite">
          {selected ? (
            <div className="fresh" key={selected.id}>
              <NodePanel
                runId={run.id} node={selected} nodes={nodes} edges={edges} focus={focus} to={to}
                onSelect={select} onToggle={toggle}
              />
              <fieldset className="highlight">
                <legend>Highlight</legend>
                <label>
                  <span>Links</span>
                  <select value={direction} onChange={(e) => setDirection(e.target.value as typeof direction)}>
                    <option value="both">In both directions</option>
                    <option value="out">What it depends on</option>
                    <option value="in">What depends on it</option>
                  </select>
                </label>
                <label>
                  <span>Path to</span>
                  <select value={pathTo} onChange={(e) => setPathTo(e.target.value)}>
                    <option value="">Choose a box</option>
                    {nodes
                      .filter((n) => n.id !== picked && !n.open)
                      .map((n) => <option key={n.id} value={n.id}>{fullLabel(n, nodes)}</option>)}
                  </select>
                </label>
                {pathTo && !path && <p className="muted">No path along the links shown now.</p>}
                <label className="check">
                  <input type="checkbox" checked={isolate} onChange={() => setIsolate(!isolate)} />
                  Hide everything else
                </label>
              </fieldset>
            </div>
          ) : link ? (
            <div className="fresh" key={edgeId(link)}>
              <LinkPanel
                runId={run.id} link={link} back={edges.find((e) => e.source === link.target && e.target === link.source)}
                nodes={nodes} focus={focus} onSelect={select}
              />
            </div>
          ) : (
            <>
              <h2>How to read the map</h2>
              <ul className="notes">
                <li>An arrow points from the code that depends to what it depends on</li>
                <li>Click a box or an arrow to see the code behind it</li>
                <li>Double-click a box, or press its +, to look inside</li>
                <li>Drag a box to move it; Start view puts everything back</li>
              </ul>
              <p className="muted">
                {count(data.files_on_map)} of {count(data.files_scanned)} files read are on the map; documents,
                settings and data files are not.{' '}
                {!!data.layers.other &&
                  `${count(data.layers.other)} gave no sign of their layer and are left unclassified. `}
                {hiddenLayers.has('tests') && !!data.layers.tests && 'Tests are hidden until you tick them.'}
              </p>
            </>
          )}
        </aside>
      </div>
    </div>
  )
}

/** The boxes and links that stay bright. Null when nothing is selected. */
function highlight(
  nodes: MapNode[], edges: MapEdge[], selection: Selection, direction: 'both' | 'out' | 'in',
  path: string[] | null,
): { lit: Set<string> | null; litEdges: Set<string> | null } {
  if (!selection) return { lit: null, litEdges: null }
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const below = (id: string, top: string) => {
    for (let at: string | null | undefined = id; at; at = byId.get(at)?.parent) if (at === top) return true
    return false
  }
  let links: MapEdge[]
  if (path) {
    const steps = new Set(path.slice(1).map((id, i) => edgeId({ source: path[i], target: id })))
    links = edges.filter((e) => steps.has(edgeId(e)))
  } else if ('source' in selection) {
    links = edges.filter((e) => edgeId(e) === edgeId(selection))
  } else {
    links = edges.filter(
      (e) =>
        (direction !== 'in' && below(e.source, selection.node)) ||
        (direction !== 'out' && below(e.target, selection.node)),
    )
  }
  const lit = new Set(links.flatMap((e) => [e.source, e.target]))
  if ('node' in selection) {
    if (!byId.has(selection.node)) return { lit: null, litEdges: null }
    for (const n of nodes) if (below(n.id, selection.node)) lit.add(n.id)
  }
  // Frames around bright boxes stay bright too.
  for (const id of [...lit])
    for (let at = byId.get(id)?.parent; at; at = byId.get(at)?.parent) lit.add(at)
  return { lit, litEdges: new Set(links.map(edgeId)) }
}

/** "server / Backend": labels repeat between applications. */
function fullLabel(node: MapNode, nodes: MapNode[]): string {
  const parent = nodes.find((n) => n.id === node.parent)
  return parent ? `${fullLabel(parent, nodes)} / ${node.label}` : node.label
}

interface PanelProps {
  runId: string
  nodes: MapNode[]
  focus: string | null
  onSelect: (selection: Selection) => void
}

function NodePanel({ runId, node, nodes, edges, focus, onSelect, onToggle, to }: PanelProps & {
  node: MapNode
  edges: MapEdge[]
  to: To
  onToggle: (id: string) => void
}) {
  const details = useQuery({
    queryKey: ['map-details', runId, node.id, focus],
    queryFn: () => api.mapDetails(runId, node.id, focus),
    staleTime: Infinity,
  })
  const name = (id: string) => fullLabel(nodes.find((n) => n.id === id)!, nodes)
  const related = (title: string, links: MapEdge[], other: (e: MapEdge) => string) =>
    links.length > 0 && (
      <>
        <h3>{title}</h3>
        <ul className="facts">
          {links.map((e) => (
            <li key={edgeId(e)}>
              <button className="link" onClick={() => onSelect({ source: e.source, target: e.target })}>
                {name(other(e))} <span className="muted">{linkText(e.types)}</span>
              </button>
            </li>
          ))}
        </ul>
      </>
    )
  const data = details.data
  return (
    <section>
      <h2>{node.label}</h2>
      <p className="muted">
        {kindText(node)}
        {node.layer && ` · ${LAYERS[node.layer]}`}
        {node.confidence !== null && node.confidence > 0 && certainty(node.confidence) &&
          ` (${certainty(node.confidence)})`}
      </p>
      {node.path && <p><code>{node.path}</code></p>}
      {node.files > 0 && (
        <p className="muted">
          {node.kind !== 'file' && `${plural(node.files, 'file')} · `}
          {plural(node.lines, 'line')} · {plural(node.symbols, 'definition')}
          {node.routes > 0 && ` · ${plural(node.routes, 'route')}`}
        </p>
      )}
      <p className="row wrap">
        {node.kind === 'file' && (
          <>
            <Link className="button small" to={`/files/${node.id}`}><Code aria-hidden="true" />Open the source</Link>
            <Link className="button small" to={to('impact', `at=${node.id}`)}><Radar aria-hidden="true" />Check impact</Link>
          </>
        )}
        {node.can_open && (
          <button className="button small" onClick={() => onToggle(node.id)}>{node.open ? 'Close' : 'Look inside'}</button>
        )}
      </p>
      {details.error && <Failure error={details.error} />}
      {data && (data.signals.length > 0 || data.unclassified > 0) && (
        <>
          <h3>Why it is here</h3>
          <ul className="facts">
            {data.signals.map((s, i) => (
              <li key={i}>
                {node.kind !== 'file' && s.files > 1 && `${count(s.files)} files, for example `}
                <Link to={s.line ? lineLink(s.file_id, s.line) : `/files/${s.file_id}`}>
                  <code>{s.path.split('/').pop()}{s.line ? `:${s.line}` : ''}</code>
                </Link>{' '}
                <span className="muted">
                  {signalText(s.rule, s.detail)}
                  {!node.layer && s.layer && ` → ${LAYERS[s.layer]}`}
                </span>
              </li>
            ))}
            {data.unclassified > 0 && (
              <li className="muted">{plural(data.unclassified, 'file')} gave no sign of their layer.</li>
            )}
          </ul>
        </>
      )}
      {related('Depends on', edges.filter((e) => e.source === node.id), (e) => e.target)}
      {related('Used by', edges.filter((e) => e.target === node.id), (e) => e.source)}
      {data && node.kind !== 'file' && data.key_files.length > 0 && (
        <>
          <h3>Most connected files</h3>
          <ul className="facts">
            {data.key_files.map((f) => (
              <li key={f.file_id}>
                <Link to={`/files/${f.file_id}`}><code>{f.path}</code></Link>{' '}
                <span className="muted">{plural(f.links, 'link')}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      {!!data?.manifests.length && (
        <p className="muted">
          An application because of{' '}
          {data.manifests.map((m) => (
            <Link key={m.file_id} to={`/files/${m.file_id}`}><code>{m.path}</code> </Link>
          ))}
        </p>
      )}
    </section>
  )
}

function LinkPanel({ runId, link, back, nodes, focus, onSelect }: PanelProps & {
  link: MapEdge
  back?: MapEdge
}) {
  const evidence = useQuery({
    queryKey: ['map-evidence', runId, link.source, link.target, focus],
    queryFn: () => api.mapEvidence(runId, link.source, link.target, focus),
    staleTime: Infinity,
  })
  const end = (id: string) => (
    <button className="link" onClick={() => onSelect({ node: id })}>
      {fullLabel(nodes.find((n) => n.id === id)!, nodes)}
    </button>
  )
  const items = evidence.data?.items.filter((i) => i.type in link.types) ?? []
  return (
    <section>
      <h2>{end(link.source)} → {end(link.target)}</h2>
      <p className="muted">{linkText(link.types)}</p>
      {back && (
        <p>
          <button className="link" onClick={() => onSelect({ source: back.source, target: back.target })}>
            See the other direction
          </button>{' '}
          <span className="muted">{linkText(back.types)}</span>
        </p>
      )}
      {'REQUESTS' in link.types && (
        <p className="muted">
          Requests are matched by comparing the URL in the code with the paths of the routes.
        </p>
      )}
      {evidence.error && <Failure error={evidence.error} />}
      <h3>The code behind it</h3>
      {evidence.isPending && <Skeleton rows={3} />}
      <ul className="facts">
        {items.map((item, i) => (
          <li key={i}>
            <Link to={lineLink(item.file_id, item.line)}><code>{item.path}:{item.line}</code></Link>
            <br />
            <span className="muted">
              {item.type === 'CONNECTS' ? (
                signalText(item.rule, item.target)
              ) : (
                <>
                  {item.type !== 'IMPORTS' && `${item.source} `}{LINK_TYPES[item.type]}{' '}
                  {item.target_file_id ? (
                    <Link
                      to={item.target_line
                        ? lineLink(item.target_file_id, item.target_line)
                        : `/files/${item.target_file_id}`}
                    >
                      {item.target}
                    </Link>
                  ) : item.target}
                </>
              )}
              {certainty(item.confidence) && ` · ${certainty(item.confidence)}`}
            </span>
          </li>
        ))}
      </ul>
      {evidence.data && evidence.data.total > evidence.data.items.length && (
        <p className="muted">
          Showing the first {count(evidence.data.items.length)} of {count(evidence.data.total)}.
        </p>
      )}
    </section>
  )
}

/** The same boxes as nested text, for keyboards and screen readers. */
function BoxList({ nodes, picked, onSelect, onToggle, parent = null }: {
  nodes: MapNode[]
  picked: string | null
  parent?: string | null
  onSelect: (selection: Selection) => void
  onToggle: (id: string) => void
}) {
  const present = new Set(nodes.map((n) => n.id))
  const here = nodes.filter((n) => (n.parent && present.has(n.parent) ? n.parent : null) === parent)
  return (
    <ul className="box-list">
      {here.map((n) => (
        <li key={n.id}>
          {n.can_open && (
            <button
              aria-expanded={n.open}
              aria-label={`${n.open ? 'Close' : 'Open'} ${n.label}`}
              onClick={() => onToggle(n.id)}
            >
              {n.open ? '−' : '+'}
            </button>
          )}{' '}
          <button className="link" aria-current={n.id === picked || undefined} onClick={() => onSelect({ node: n.id })}>
            {n.label}{' '}
            <span className="muted">
              {kindText(n)}{n.layer && ` · ${LAYERS[n.layer]}`}{n.files > 1 && ` · ${count(n.files)} files`}
            </span>
          </button>
          {n.open && (
            <BoxList nodes={nodes} picked={picked} onSelect={onSelect} onToggle={onToggle} parent={n.id} />
          )}
        </li>
      ))}
    </ul>
  )
}
