import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { ArrowRight, Boxes, Code, Info, Radar, X } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, type Analysis, type Layer, type MapEdge, type MapNode } from './api'
import { ArchitectureCanvas, type Selection } from './ArchitectureCanvas'
import { Composer, Thread } from './Chat'
import { CodePicker } from './CodePicker'
import {
  certainty, count, edgeId, kindText, LAYERS, lineLink, LINK_TYPES, linkLook, linkText, plural, purposeOf, signalText,
} from './format'
import { filter, findPath } from './mapLayout'
import { NeedsScan } from './NeedsScan'
import { useChat, type Answer } from './threads'
import { calm } from './tour'
import { Empty, Failure, Menu, Skeleton, Tabs } from './ui'
import { aiQuery } from './workspace'
import { Splitter } from './Splitter'
import { usePane } from './usePane'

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
  const [moving, setMoving] = useState(localStorage.getItem('codereveal:moving-lines') !== 'off')

  // The boxes that an answer is about light up one after another, until something else is chosen
  const [told, setTold] = useState<{ ids: string[]; shown: number } | null>(null)
  useEffect(() => {
    if (!told || told.shown >= told.ids.length) return
    const next = setTimeout(() => setTold({ ...told, shown: told.shown + 1 }), 650)
    return () => clearTimeout(next)
  }, [told])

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
    () => (told ? highlightAll(nodes, edges, told.ids.slice(0, told.shown)) : highlight(nodes, edges, selection, direction, path)),
    [nodes, edges, selection, direction, path, told],
  )
  const shown = useMemo(() => {
    if (!isolate || !lit) return { nodes, edges }
    return { nodes: nodes.filter((n) => lit.has(n.id)), edges: edges.filter((e) => litEdges!.has(edgeId(e))) }
  }, [isolate, lit, litEdges, nodes, edges])

  const select = useCallback(
    (next: Selection) => {
      setPathTo('')
      setTold(null)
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
      setTold(null)
      // Opening something else ends the focus on a searched file.
      change({ open: next.length ? next : [''], focus: null, pick: id })
    },
    [data, change],
  )

  const panel = usePane('architecture-details', 'right')
  const ai = useQuery(aiQuery).data
  const chat = useChat<Asked>(`map ${run.id}`, (question, at, history) =>
    api.mapQuestion(run.id, { question, history, open: at.open, focus: at.focus, picked: at.pick }))
  // The map may have changed since the question; the boxes of the answer are on the one from then.
  const show = ({ boxes = [] }: Answer, at: Asked) => {
    if (!boxes.length) return
    change({ open: at.open, focus: at.focus, pick: null })
    setView('map')
    setTold({ ids: boxes.map((b) => b.id), shown: calm() ? boxes.length : 1 })
  }
  const ask = async (question: string, at: Asked, about: string) => {
    const answer = await chat.send(question, at, about)
    if (answer?.found && mounted.current) show(answer, at)
  }
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => void (mounted.current = false)
  }, [])
  if (map.error) return <div className="page"><Failure error={map.error} retry={() => map.refetch()} /></div>
  if (!data) return <div className="pad"><Skeleton rows={1} height={480} /></div>
  const flip = (set: Set<string>, key: string) => {
    const next = new Set(set)
    if (!next.delete(key)) next.add(key)
    return next
  }
  const selected = nodes.find((n) => n.id === picked)
  const link = selection && 'source' in selection ? edges.find((e) => edgeId(e) === edgeId(selection)) : null
  const picks = selected ? [selected.id] : link ? [link.source, link.target] : []
  const labels = picks.map((id) => nodes.find((n) => n.id === id)?.label)
  const subject = labels.length ? labels.join(' → ') : 'this map'
  const types = new Set(data.edges.flatMap((e) => Object.keys(e.types)))

  const layers = (Object.keys(LAYERS) as Layer[]).filter((layer) => data.layers[layer])
  return (
    <div className="workbench">
      <div className="work-body" {...panel.frame}>
        <section className="stage" aria-label="Architecture">
          <h1 className="sr-only">Architecture explorer</h1>
          <div className="toolbar">
            <CodePicker
              runId={run.id} label="Find a file, function or route on the map" placeholder="Find on the map"
              onPick={(hit) => {
                setHiddenLayers((old) => new Set([...old].filter((l) => l !== hit.layer)))
                setTold(null)
                change({ focus: hit.file_id, pick: hit.file_id })
              }}
            />
            <button className="button small" onClick={() => {
              setTold(null)
              change({ open: null, focus: null, pick: null })
              setStart((n) => n + 1)
            }}>Start view</button>
            <button className="button small" onClick={() => {
              setTold(null)
              change({ open: [''], focus: null, pick: null })
            }}>Close all</button>
            <Menu label="How to read the map" className="map-help" chevron={false} trigger={<Info aria-hidden="true" />}>
              {() => (
                <>
                  <h2>How to read the map</h2>
                  <ul className="notes">
                    <li>An arrow points from the code that depends to what it depends on</li>
                    <li>{ai?.enabled ? 'Click a box or an arrow, then ask about it in the chat' : 'Click a box or an arrow to see the code behind it'}</li>
                    <li>Double-click a box, or press its +, to look inside</li>
                    <li>Drag a box, or the title of an open group, to move it. Drag anywhere else to move around. Start view puts everything back</li>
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
            </Menu>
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
              moving={moving}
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
              <label className="check">
                <input
                  type="checkbox" checked={moving}
                  onChange={() => {
                    localStorage.setItem('codereveal:moving-lines', moving ? 'off' : 'on')
                    setMoving(!moving)
                  }}
                /> Moving lines
              </label>
            </fieldset>
          </div>
        </section>

        <Splitter pane={panel} label={ai?.enabled ? 'the chat' : 'the details'} />
        <aside className="inspector talk" aria-label={ai?.enabled ? 'Chat about the map' : 'Details'}>
          <div className="panel-scroll">
          <div aria-live="polite">
          {/* With the chat, people ask instead of reading a list of facts. */}
          {ai && !ai.enabled && (selected ? (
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
          ) : <p className="muted">Pick a box or an arrow to see the code behind it.</p>)}
          {ai?.enabled && !chat.turns.length && (
            <>
              <h2>Ask about the architecture</h2>
              <p className="muted">Pick a box or an arrow to ask about it, or ask about the whole map. The parts an answer is about light up.</p>
            </>
          )}
          </div>
          <Thread
            chat={chat} onSend={(...asked) => void ask(...asked)}
            onAbout={(at) => {
              setTold(null)
              change({ open: at.open, focus: at.focus, pick: at.pick.length ? at.pick : null })
            }}
            none="The map and the code behind it do not answer that. Name a box, a file or a function."
            extra={(answer, at) => !!answer.boxes?.length && (
              <ol className="told-boxes" aria-label="Boxes of this answer">
                {answer.boxes.map((box, i) => (
                  <li key={box.id} data-lit={!!told && told.ids.slice(0, told.shown).includes(box.id)}>
                    {i > 0 && <ArrowRight aria-hidden="true" />}
                    <button title={`Choose ${box.label} on the map`} onClick={() => {
                      setTold(null)
                      change({ open: at.open, focus: at.focus, pick: box.id })
                    }}>{box.label}</button>
                  </li>
                ))}
                <li className="again"><button onClick={() => show(answer, at)}>Show on the map</button></li>
              </ol>
            )}
          />
          </div>
          {ai?.enabled && picks.length > 0 && (
            <div className="asking" key={subject}>
              <span>About <strong>{subject}</strong></span>
              {selected?.kind === 'file' && (
                <>
                  <Link className="icon-button" to={`/files/${selected.id}`} aria-label="Open the source" data-tip="Open the source"><Code aria-hidden="true" /></Link>
                  <Link className="icon-button" to={to('impact', `at=${selected.id}`)} aria-label="Check impact" data-tip="Check impact"><Radar aria-hidden="true" /></Link>
                </>
              )}
              <button className="icon-button" aria-label="Ask about the whole map" data-tip="Ask about the whole map" onClick={() => select(null)}><X aria-hidden="true" /></button>
            </div>
          )}
          {ai?.enabled && (
            <Composer
              busy={chat.busy} label={`Question about ${subject}`} placeholder={`Ask about ${subject}`}
              starters={picks.length === 2 ? STARTERS.arrow : picks.length ? STARTERS.box : chat.turns.length ? [] : STARTERS.map}
              onSend={(text) => void ask(text, { open, focus, pick: picks }, subject)}
            >
              <p className="muted">Your question, the map and the matching code go to {ai.host}</p>
            </Composer>
          )}
        </aside>
      </div>
    </div>
  )
}

/** What was on the map when a question was asked. */
interface Asked { open: string[] | null; focus: string | null; pick: string[] }
const STARTERS = {
  map: ['Explain this architecture', 'Where should I start reading?', 'How does data reach the database?'],
  box: ['What does this part do?', 'Why does it need the parts it points to?', 'What breaks if I change it?'],
  arrow: ['Why is this arrow here?', 'What goes over from one to the other?'],
}

/** Several boxes with what is inside them, and the links from one to another. */
function highlightAll(nodes: MapNode[], edges: MapEdge[], ids: string[]) {
  const byId = new Map(nodes.map((n) => [n.id, n]))
  /** The box of the answer that this one lies in. */
  const owner = (id: string) => {
    for (let at: string | null | undefined = id; at; at = byId.get(at)?.parent) if (ids.includes(at)) return at
  }
  const lit = new Set(nodes.filter((n) => owner(n.id)).map((n) => n.id))
  if (!lit.size) return { lit: null, litEdges: null }
  for (const id of [...lit]) for (let at = byId.get(id)?.parent; at; at = byId.get(at)?.parent) lit.add(at)
  const between = edges.filter((e) => {
    const [from, to] = [owner(e.source), owner(e.target)]
    return from && to && from !== to
  })
  return { lit, litEdges: new Set(between.map(edgeId)) }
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
      {purposeOf(node) && <p>{purposeOf(node)}.</p>}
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
          <h3>Read these first</h3>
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
