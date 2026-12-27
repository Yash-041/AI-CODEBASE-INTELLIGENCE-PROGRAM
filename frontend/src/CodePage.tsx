import { useQuery } from '@tanstack/react-query'
import { Code, ExternalLink, PanelLeft, Radar, Route as RouteIcon } from 'lucide-react'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { AiExplanation } from './Ai'
import { type CallSite, type CodeSymbol, type FileDetail } from './api'
import { CodePicker } from './CodePicker'
import { explainFile, explainSymbol } from './explain'
import { FileTree } from './FileTree'
import type { Token } from './highlight'
import {
  bytes, certainty, count, fileName, kindLabel, lineLink, plural, reason, routePath, unresolvedReason,
} from './format'
import { KindIcon } from './icons'
import { seen } from './motion'
import { Rich } from './Rich'
import { CopyButton, Empty, Failure, Skeleton, Tabs } from './ui'
import { dependentsQuery, fileQuery, symbolQuery, useKeyFiles, useWorkspace } from './workspace'
import { Splitter } from './Splitter'
import { usePane } from './usePane'

export default function CodePage() {
  const id = useParams().id
  const fileId = useLocation().pathname.startsWith('/files/') ? id! : ''
  const work = useWorkspace()
  const file = useQuery(fileQuery(fileId))
  const files = usePane('code-files', 'left', { least: 180 })
  const [phone] = useState(innerWidth <= 900)
  const [onPhone, setOnPhone] = useState(!fileId) // on a phone the file comes first
  const tree = phone ? onPhone : files.open
  const setTree = phone ? setOnPhone : files.toggle
  const navigate = useNavigate()
  // The scan of the file on screen, which may be older than the newest one.
  const runId = file.data?.analysis_run_id ?? work.run?.id
  useEffect(() => {
    if (file.data) sessionStorage.setItem('codereveal:file', JSON.stringify([file.data.analysis_run_id, file.data.id]))
  }, [file.data])
  if (work.error) return <div className="page"><Failure error={work.error} /></div>
  return (
    <div className="workbench code" {...files.frame} data-list={tree}>
      <title>{file.data ? fileName(file.data.path) : 'Code explorer'}</title>
      <aside className="list-pane" aria-label="Files">
        <div className="pane-head">
          {runId && (
            <CodePicker
              runId={runId} label="Find a file or definition" placeholder="Find a file or definition"
              onPick={(hit) => navigate(hit.line ? lineLink(hit.file_id, hit.line) : `/files/${hit.file_id}`)}
            />
          )}
        </div>
        <div className="tree-pane">
          {runId ? <FileTree key={runId} runId={runId} current={file.data?.path} /> : <Skeleton rows={8} />}
        </div>
      </aside>
      <Splitter pane={files} label="the files" />
      {fileId
        ? file.error ? <div className="pad"><Failure error={file.error} /></div>
          : file.data ? <FileView key={fileId} file={file.data} onTree={() => setTree(!tree)} tree={tree} to={work.to} />
          : <div className="pad"><Skeleton rows={12} /></div>
        : runId && <NoFile runId={runId} />}
    </div>
  )
}

function NoFile({ runId }: { runId: string }) {
  const files = useKeyFiles(runId, 8)
  return (
    <div className="start">
      <h1>Open a file to read it with its links</h1>
      <p className="muted">Pick one from the tree, or begin with the files that the rest of the code leans on.</p>
      <ul className="choices cascade" ref={seen}>
        {files.map((f) => (
          <li key={f.file_id}>
            <Link to={`/files/${f.file_id}`}>
              <KindIcon kind="file" />
              <span className="mono"><span className="owner">{f.path.slice(0, f.path.lastIndexOf('/') + 1)}</span>{fileName(f.path)}</span>
              <span className="muted">{plural(f.links, 'link')}</span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  )
}

type Panel = 'explain' | 'links' | 'outline'

function FileView({ file, tree, onTree, to }: {
  file: FileDetail
  tree: boolean
  onTree: () => void
  to: (section?: string, query?: string) => string
}) {
  const navigate = useNavigate()
  const match = useLocation().hash.match(/^#L(\d+)(?:-(\d+))?$/)
  const start = match ? Number(match[1]) : 0
  const end = match ? Number(match[2] ?? match[1]) : 0
  const [panel, setPanel] = useState<Panel>('explain')
  const panelPane = usePane('code-explanation', 'right', { under: true })
  // Set while the reader marks lines, which are on screen already.
  const marking = useRef(false)

  useEffect(() => {
    if (start && !marking.current) document.getElementById(`L${start}`)?.scrollIntoView({ block: 'center' })
    marking.current = false
  }, [file.id, start])
  const mark = useCallback((from: number, until: number) => {
    marking.current = true
    navigate(until > from ? `#L${from}-${until}` : `#L${from}`, { replace: true })
  }, [navigate])

  // The symbol whose range was linked to, or else the innermost one around the line.
  const selected = file.symbols
    .filter((s) => start && s.start_line <= start && s.end_line >= end)
    .sort((a, b) => a.end_line - a.start_line - (b.end_line - b.start_line))[0]
  const route = file.routes.find((r) => (selected && r.handler_id === selected.id) || (start && r.line === start))
  const github = `https://github.com/${file.repository}/blob/${file.commit_sha}/${file.path
    .split('/')
    .map(encodeURIComponent)
    .join('/')}${start ? `#L${start}-L${end}` : ''}`
  return (
    <div className="work-body" {...panelPane.frame}>
      <section className="stage" aria-label="File">
        <div className="toolbar">
          <button className="icon-button" aria-label={tree ? 'Hide the files' : 'Show the files'} aria-pressed={tree} onClick={onTree}>
            <PanelLeft aria-hidden="true" />
          </button>
          <h1 className="mono file-path">
            <span className="owner">{file.path.slice(0, file.path.lastIndexOf('/') + 1)}</span>{fileName(file.path)}
          </h1>
          <CopyButton text={file.path} label="Copy the path" />
          <span className="grow" />
          <span className="muted file-size">
            {[file.language, file.line_count !== null && plural(file.line_count, 'line'), bytes(file.size)].filter(Boolean).join(', ')}
          </span>
          <a className="icon-button" href={github} target="_blank" rel="noreferrer" aria-label="View on GitHub" data-tip="View on GitHub">
            <ExternalLink aria-hidden="true" />
          </a>
        </div>
        {(file.parse_status === 'failed' || file.parse_status === 'partial' || file.redactions > 0) && (
          <div className="warnings">
            {file.parse_status === 'failed' && <p>This file could not be parsed ({file.parse_error}).</p>}
            {file.parse_status === 'partial' && <p>Part of this file was not understood ({file.parse_error}). Some facts may be missing.</p>}
            {file.redactions > 0 && <p>{plural(file.redactions, 'value')} that {file.redactions === 1 ? 'looks' : 'look'} like credentials {file.redactions === 1 ? 'is' : 'are'} hidden below.</p>}
          </div>
        )}
        {file.content === null ? (
          <Empty icon={Code} title="No source to show">
            {file.status === 'skipped' ? `This file was not read: ${reason(file.skip_reason)}.`
              : file.status === 'metadata' ? 'Lockfiles are listed but not read.'
              : 'This scan was made before source text was stored. Scan the repository again.'}
          </Empty>
        ) : (
          <Source content={file.content} language={file.language} start={start} end={end} onMark={mark} />
        )}
      </section>
      <Splitter pane={panelPane} label="the explanation" />
      <aside className="inspector" aria-label="About this code">
        <Tabs
          label="About this code" value={panel} onChange={setPanel}
          items={[{ value: 'explain', text: 'Explanation' }, { value: 'links', text: 'References' }, { value: 'outline', text: 'Outline' }]}
        />
        <div key={`${panel} ${selected?.id}`} className="fresh">
          {panel === 'outline' ? <Outline file={file} selectedId={selected?.id} />
            : selected ? <SymbolPanel symbol={selected} file={file} panel={panel} to={to} flowId={route?.id ?? selected.id} />
            : <FilePanel file={file} panel={panel} to={to} />}
        </div>
      </aside>
    </div>
  )
}

function FilePanel({ file, panel, to }: { file: FileDetail; panel: Panel; to: (section?: string, query?: string) => string }) {
  const dependents = useQuery(dependentsQuery(file.id))
  if (panel === 'links') return <Dependents nodeId={file.id} title="this file" />
  return (
    <>
      <h2 className="mono">{fileName(file.path)}</h2>
      <Rich lines={explainFile(file, dependents.data?.incoming ?? [])} />
      <p className="row wrap"><Link className="button small" to={to('impact', `at=${file.id}`)}><Radar aria-hidden="true" />Check impact</Link></p>
      <p className="muted">Select a line, or a definition in the outline, to have it explained. The text above is worked out from the scan.</p>
      {file.content !== null && <AiExplanation nodeId={file.id} about="code" label="Explain with AI" />}
    </>
  )
}

function SymbolPanel({ symbol, file, panel, to, flowId }: {
  symbol: CodeSymbol
  file: FileDetail
  panel: Panel
  to: (section?: string, query?: string) => string
  flowId: string
}) {
  const detail = useQuery(symbolQuery(symbol.id))
  const dependents = useQuery(dependentsQuery(symbol.id))
  if (detail.error) return <Failure error={detail.error} />
  return (
    <>
      <h2 className="mono">{symbol.qualified_name}</h2>
      <p className="muted">{kindLabel(symbol)}, lines {symbol.start_line}–{symbol.end_line}</p>
      {panel === 'explain' ? (
        <>
          <pre className="signature">{symbol.signature}</pre>
          {detail.data && !dependents.isPending
            ? <Rich lines={explainSymbol(detail.data, dependents.data?.incoming ?? [], file.routes.filter((r) => r.handler_id === symbol.id))} />
            : <Skeleton rows={4} />}
          <p className="row wrap">
            <Link className="button small" to={to('impact', `at=${symbol.id}`)}><Radar aria-hidden="true" />Check impact</Link>
            {['function', 'method'].includes(symbol.kind) && (
              <Link className="button small" to={to('flows', `start=${flowId}`)}><RouteIcon aria-hidden="true" />Follow the flow</Link>
            )}
          </p>
          <AiExplanation nodeId={symbol.id} about="code" label="Explain with AI" />
        </>
      ) : (
        <>
          <Dependents nodeId={symbol.id} title={symbol.name} />
          {!!detail.data?.calls.length && (
            <>
              <h3>Calls <span className="muted num">{count(detail.data.calls.length)}</span></h3>
              <ul className="facts">
                {detail.data.calls.map((call, i) => (
                  <li key={i}>
                    <CallTarget call={call} />{' '}
                    <Link className="muted" to={lineLink(symbol.file_id, call.line)}>line {call.line}</Link>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </>
  )
}

const Source = memo(function Source(props: {
  content: string
  language: string | null
  start: number
  end: number
  onMark: (start: number, end: number) => void
}) {
  const { content, language, onMark } = props
  const lines = useMemo(() => content.replace(/\n$/, '').split('\n'), [content])
  const colors = useColors(content, language)
  return (
    <div
      className="source" tabIndex={0} role="region" aria-label="Source code"
      onClick={(event) => {
        const line = Number((event.target as HTMLElement).closest<HTMLElement>('[data-line]')?.dataset.line)
        if (!line) return
        event.preventDefault()
        if (event.shiftKey && props.start) onMark(Math.min(line, props.start), Math.max(line, props.end))
        else onMark(line, line)
      }}
    >
      {lines.map((line, i) => {
        const n = i + 1
        const marked = n >= props.start && n <= props.end
        return (
          <div key={n} id={`L${n}`} className={marked ? 'line marked' : 'line'}>
            <a href={`#L${n}`} data-line={n} aria-label={`Line ${n}`} tabIndex={-1}>{n}</a>
            <code>
              {line === '' ? ' ' : colors
                ? colors[i]?.map((token, k) => <span key={k} className={token.look}>{token.text}</span>)
                : line}
            </code>
          </div>
        )
      })}
    </div>
  )
})

const COLOR_LIMIT = 300_000 // characters; longer files would freeze the page

/** The source as coloured tokens per line. Null until ready, or if it stays plain. */
function useColors(content: string, language: string | null) {
  const [result, setResult] = useState<{ content: string; lines: Token[][] | null } | null>(null)
  useEffect(() => {
    if (!language || content.length > COLOR_LIMIT) return
    let current = true
    import('./highlight').then(
      ({ highlight }) => current && setResult({ content, lines: highlight(content, language) }),
      () => {}, // plain text is fine
    )
    return () => {
      current = false
    }
  }, [content, language])
  return result?.content === content ? result.lines : null
}

function CallTarget({ call }: { call: CallSite }) {
  const text = <code>{callText(call)}</code>
  const { target } = call
  if (target?.file_id && target.start_line)
    return (
      <>
        <Link
          to={lineLink(target.file_id, target.start_line, target.end_line ?? undefined)}
          title={`${target.name}, ${target.path}:${target.start_line}`}
        >
          {text}
        </Link>
        {call.kind === 'ref' && <span className="muted"> used here, not called</span>}
      </>
    )
  return (
    <>
      {text}{' '}
      <span className="muted">
        {call.resolution === 'external' && `outside code (${call.detail})`}
        {call.resolution === 'unresolved' && `not linked: ${unresolvedReason(call.detail)}`}
      </span>
    </>
  )
}

const DEPENDENT_TITLES: Record<string, string> = {
  CALLS: 'Called by',
  RENDERS: 'Rendered by',
  USES: 'Used without a call by',
  INHERITS: 'Extended by',
  ROUTES_TO: 'Handles',
  IMPORTS: 'Imported by',
}

/** Everything that depends on a file or symbol, each with the line that shows it. */
function Dependents({ nodeId, title }: { nodeId: string; title: string }) {
  const links = useQuery(dependentsQuery(nodeId))
  const groups = links.data?.incoming.filter((g) => g.type in DEPENDENT_TITLES) ?? []
  if (links.isPending) return <Skeleton rows={3} />
  if (groups.length === 0) return <p className="muted">Nothing in the scan depends on {title}.</p>
  return groups.map((group) => (
    <div key={group.type}>
      <h3>{DEPENDENT_TITLES[group.type]} <span className="muted num">{count(group.total)}</span></h3>
      <ul className="facts">
        {group.items.map(({ node, evidence, occurrences, confidence }) => (
          <li key={node.id}>
            <Link to={lineLink(node.file_id!, evidence[0].line)}><code>{node.name}</code></Link>{' '}
            <span className="muted">
              {node.kind === 'file' ? `line ${evidence[0].line}` : `${node.path}:${evidence[0].line}`}
              {occurrences > 1 && ` and ${count(occurrences - 1)} more`}
              {certainty(confidence) && ` · ${certainty(confidence)}`}
            </span>
          </li>
        ))}
      </ul>
      {group.total > group.items.length && (
        <p className="muted">Showing the first {count(group.items.length)}.</p>
      )}
    </div>
  ))
}

const callText = (call: { kind: string; callee: string }) =>
  call.kind === 'jsx' ? `<${call.callee}>` : call.kind === 'new' ? `new ${call.callee}` : call.callee

function Outline({ file, selectedId }: { file: FileDetail; selectedId?: string }) {
  const depth = new Map<string, number>()
  for (const s of file.symbols) depth.set(s.id, s.parent_id ? (depth.get(s.parent_id) ?? 0) + 1 : 0)
  return (
    <>
      {file.symbols.length === 0 && (
        <p className="muted">
          {file.parse_status === 'parsed'
            ? 'No definitions in this file.'
            : 'Not available for this file.'}
        </p>
      )}
      <ul className="facts outline">
        {file.symbols.map((s) => (
          <li key={s.id} style={{ paddingLeft: (depth.get(s.id) ?? 0) * 14 }}>
            <Link
              to={lineLink(file.id, s.start_line, s.end_line)}
              aria-current={s.id === selectedId ? 'true' : undefined}
            >
              <code>{s.name}</code>
            </Link>{' '}
            <span className="muted">{kindLabel(s)}</span>
          </li>
        ))}
      </ul>
      {file.routes.length > 0 && (
        <>
          <h3>Routes</h3>
          <ul className="facts">
            {file.routes.map((route) => (
              <li key={route.id}>
                <span className="method">{route.method}</span>{' '}
                <Link to={lineLink(file.id, route.line)}><code>{routePath(route)}</code></Link>
              </li>
            ))}
          </ul>
        </>
      )}
      {file.imports.length > 0 && (
        <details>
          <summary>{count(file.imports.length)} imports</summary>
          <ul className="facts">
            {file.imports.map((item, i) => (
              <li key={i}>
                <Link to={lineLink(file.id, item.line)}>
                  <code>
                    {'.'.repeat(item.level) + item.module}
                    {item.name && ` → ${item.name}`}
                    {item.alias && ` as ${item.alias}`}
                  </code>
                </Link>{' '}
                <span className="muted">
                  {item.resolution === 'resolved' && <Link to={`/files/${item.target_id}`}>open file</Link>}
                  {item.resolution === 'external' && 'outside code'}
                  {item.resolution === 'unresolved' && `not linked: ${unresolvedReason(item.detail)}`}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {file.exports.length > 0 && (
        <details>
          <summary>{count(file.exports.length)} exports</summary>
          <ul className="facts">
            {file.exports.map((item, i) => (
              <li key={i}>
                <Link to={lineLink(file.id, item.line)}><code>{item.name}</code></Link>
                {item.module && <span className="muted"> from {item.module}</span>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  )
}
