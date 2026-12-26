import { useQuery } from '@tanstack/react-query'
import { memo, useEffect, useMemo } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { api, type CodeSymbol, type FileDetail } from './api'
import { bytes, count, kindLabel, lineLink, reason, routePath } from './format'

export function FilePage() {
  const id = useParams().id!
  const file = useQuery({
    queryKey: ['file', id],
    queryFn: () => api.file(id),
    staleTime: Infinity,
  })
  if (file.isPending) return <p className="muted">Loading…</p>
  if (file.error) return <p className="error" role="alert">{file.error.message}</p>
  return <FileView file={file.data} />
}

function FileView({ file }: { file: FileDetail }) {
  const match = useLocation().hash.match(/^#L(\d+)(?:-(\d+))?$/)
  const start = match ? Number(match[1]) : 0
  const end = match ? Number(match[2] ?? match[1]) : 0

  useEffect(() => {
    if (start) document.getElementById(`L${start}`)?.scrollIntoView({ block: 'center' })
  }, [file.id, start])

  // The symbol whose range was linked to, or else the innermost one around the line.
  const selected = file.symbols
    .filter((s) => start && s.start_line <= start && s.end_line >= end)
    .sort((a, b) => a.end_line - a.start_line - (b.end_line - b.start_line))[0]

  const github = `https://github.com/${file.repository}/blob/${file.commit_sha}/${file.path
    .split('/')
    .map(encodeURIComponent)
    .join('/')}${start ? `#L${start}-L${end}` : ''}`

  return (
    <div className="wide-page">
      <p>
        <Link to={`/repositories/${file.repository_id}?run=${file.analysis_run_id}`}>
          ← {file.repository}
        </Link>
      </p>
      <h1>{file.path}</h1>
      <p className="muted">
        {[file.language, file.line_count !== null && `${count(file.line_count)} lines`, bytes(file.size)]
          .filter(Boolean)
          .join(' · ')}{' '}
        · commit <code>{file.commit_sha.slice(0, 7)}</code> ·{' '}
        <a href={github} target="_blank" rel="noreferrer">View on GitHub</a>
      </p>
      {file.parse_status === 'failed' && (
        <p className="warning">This file could not be parsed ({file.parse_error}).</p>
      )}
      {file.parse_status === 'partial' && (
        <p className="warning">
          Part of this file was not understood ({file.parse_error}). Some facts may be missing.
        </p>
      )}
      {file.redactions > 0 && (
        <p className="warning">
          {count(file.redactions)} value(s) that look like credentials are hidden below.
        </p>
      )}
      {file.content === null ? (
        <p className="muted">
          {file.status === 'skipped'
            ? `This file was not read: ${reason(file.skip_reason)}.`
            : file.status === 'metadata'
              ? 'Lockfiles are listed but not read.'
              : 'This scan was made before source text was stored. Scan the repository again.'}
        </p>
      ) : (
        <div className="columns">
          <Source content={file.content} start={start} end={end} />
          <aside className="sticky">
            {selected && <SymbolPanel key={selected.id} symbol={selected} />}
            <Outline file={file} selectedId={selected?.id} />
          </aside>
        </div>
      )}
    </div>
  )
}

const Source = memo(function Source(props: { content: string; start: number; end: number }) {
  const lines = useMemo(() => props.content.replace(/\n$/, '').split('\n'), [props.content])
  return (
    <div className="source" tabIndex={0} role="region" aria-label="Source code">
      {lines.map((line, i) => {
        const n = i + 1
        const marked = n >= props.start && n <= props.end
        return (
          <div key={n} id={`L${n}`} className={marked ? 'line marked' : 'line'}>
            <Link to={`#L${n}`} replace aria-label={`Line ${n}`} tabIndex={-1}>{n}</Link>
            <code>{line || ' '}</code>
          </div>
        )
      })}
    </div>
  )
})

function SymbolPanel({ symbol }: { symbol: CodeSymbol }) {
  const detail = useQuery({
    queryKey: ['symbol', symbol.id],
    queryFn: () => api.symbol(symbol.id),
    staleTime: Infinity,
  })
  return (
    <section className="panel">
      <h2>{symbol.qualified_name}</h2>
      <p><code>{symbol.signature}</code></p>
      {symbol.docstring && <p>{symbol.docstring}</p>}
      <p className="muted">
        {kindLabel(symbol)}{symbol.details.exported && ', exported'}, lines {symbol.start_line}–{symbol.end_line}
      </p>
      {detail.error && <p className="error" role="alert">{detail.error.message}</p>}
      {!!detail.data?.calls.length && (
        <>
          <h2>Calls, as written</h2>
          <ul className="facts">
            {detail.data.calls.map((call, i) => (
              <li key={i}>
                <Link to={lineLink(symbol.file_id, call.line)}><code>{callText(call)}</code></Link>{' '}
                <span className="muted">line {call.line}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

const callText = (call: { kind: string; callee: string }) =>
  call.kind === 'jsx' ? `<${call.callee}>` : call.kind === 'new' ? `new ${call.callee}` : call.callee

function Outline({ file, selectedId }: { file: FileDetail; selectedId?: string }) {
  const depth = new Map<string, number>()
  for (const s of file.symbols) depth.set(s.id, s.parent_id ? (depth.get(s.parent_id) ?? 0) + 1 : 0)
  return (
    <section className="panel">
      <h2>Outline</h2>
      {file.symbols.length === 0 && (
        <p className="muted">
          {file.parse_status === 'parsed'
            ? 'No definitions in this file.'
            : 'Not available for this file.'}
        </p>
      )}
      <ul className="facts">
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
          <h2>Routes</h2>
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
                </Link>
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
    </section>
  )
}
