import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useDeferredValue, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type RouteHit } from './api'
import { count, kindLabel, lineLink, routePath } from './format'

export function CodeSearch({ runId }: { runId: string }) {
  const [text, setText] = useState('')
  const q = useDeferredValue(text.trim())
  const results = useQuery({
    queryKey: ['symbols', runId, q],
    queryFn: () => api.symbols(runId, q),
    enabled: q.length > 0,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  })
  return (
    <section className="panel">
      <input
        type="search"
        className="wide"
        aria-label="Find a function, class, component or type"
        placeholder="Find a function, class, component or type"
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      {q && results.error && <p className="error" role="alert">{results.error.message}</p>}
      {q && results.data && (
        <>
          <p className="muted" role="status">
            {results.data.total === 0
              ? 'Nothing found in the parsed files.'
              : `${count(results.data.total)} found` +
                (results.data.total > results.data.items.length
                  ? `, showing the first ${results.data.items.length}`
                  : '')}
          </p>
          <ul className="facts">
            {results.data.items.map((symbol) => (
              <li key={symbol.id}>
                <Link to={lineLink(symbol.file_id, symbol.start_line, symbol.end_line)}>
                  <code>{symbol.qualified_name}</code>
                </Link>{' '}
                <span className="muted">
                  {kindLabel(symbol)} · {symbol.path}:{symbol.start_line}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

// Where the route is declared, and where each prefix in front of it comes from.
const routeSource = (route: RouteHit) =>
  [
    `${route.file_path}:${route.line}`,
    ...route.full_paths.flatMap((p) => p.via.map((v) => `mounted in ${v.file}:${v.line}`)),
  ].join('\n')

export function RouteList({ runId }: { runId: string }) {
  const [open, setOpen] = useState(false)
  const routes = useQuery({
    queryKey: ['routes', runId],
    queryFn: () => api.routes(runId),
    staleTime: Infinity,
  })
  const items = routes.data?.items ?? []
  return (
    <section className="panel">
      <h2>API routes</h2>
      <p className="muted">
        Full paths, including prefixes from other files. A path starting with … may have more in
        front of it.
      </p>
      {routes.error && <p className="error" role="alert">{routes.error.message}</p>}
      <ul className="facts">
        {(open ? items : items.slice(0, 10)).map((route) => (
          <li key={route.id}>
            <span className="method">{route.method}</span>{' '}
            <Link to={lineLink(route.file_id, route.line)} title={routeSource(route)}>
              <code>{routePath(route)}</code>
            </Link>{' '}
            <span className="muted">
              {route.handler}
              {route.framework === null && ' · framework unknown'}
            </span>
          </li>
        ))}
      </ul>
      {items.length > 10 && (
        <button onClick={() => setOpen(!open)}>
          {open ? 'Show fewer' : `Show ${count(items.length)}`}
        </button>
      )}
      {routes.data && routes.data.total > items.length && open && (
        <p className="muted">{count(routes.data.total)} in total; the rest are not listed.</p>
      )}
    </section>
  )
}
