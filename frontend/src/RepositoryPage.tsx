import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, isActive, type Analysis, type Repository } from './api'
import { CodeSearch, RouteList } from './CodeFacts'
import { FileTree } from './FileTree'
import { bytes, count, reason } from './format'

export function RepositoryPage() {
  const id = useParams().id!
  const repository = useQuery({ queryKey: ['repository', id], queryFn: () => api.repository(id) })
  if (repository.isPending) return <p className="muted">Loading…</p>
  if (repository.error) return <p className="error" role="alert">{repository.error.message}</p>
  return <RepositoryView key={id} repo={repository.data} />
}

function RepositoryView({ repo }: { repo: Repository }) {
  const [params, setParams] = useSearchParams()
  const [ref, setRef] = useState(params.get('ref') ?? repo.default_branch)
  const navigate = useNavigate()
  const client = useQueryClient()

  const branches = useQuery({
    queryKey: ['branches', repo.id],
    queryFn: () => api.branches(repo.id),
    staleTime: 60_000,
  })
  const runs = useQuery({
    queryKey: ['analyses', repo.id],
    queryFn: () => api.analyses(repo.id),
    refetchInterval: (query) => (query.state.data?.some(isActive) ? 1000 : false),
  })
  const refresh = () => client.invalidateQueries({ queryKey: ['analyses', repo.id] })

  const start = useMutation({
    mutationFn: () => api.start(repo.id, ref),
    onSuccess: () => setParams({}, { replace: true }), // show the newest scan
    onSettled: refresh,
  })
  const cancel = useMutation({ mutationFn: api.cancel, onSettled: refresh })
  const remove = useMutation({
    mutationFn: () => api.remove(repo.id),
    onSuccess: () => {
      client.removeQueries({ queryKey: ['repository', repo.id] })
      client.invalidateQueries({ queryKey: ['repositories'] })
      navigate('/')
    },
  })

  const run = runs.data?.find((r) => r.id === params.get('run')) ?? runs.data?.[0]
  const error = start.error ?? cancel.error ?? remove.error ?? runs.error

  return (
    <>
      <div className="row spread">
        <h1>
          <a href={`https://github.com/${repo.owner}/${repo.name}`} target="_blank" rel="noreferrer">
            {repo.owner}/{repo.name}
          </a>
        </h1>
        <button
          className="danger"
          disabled={remove.isPending}
          onClick={() => {
            if (confirm(`Delete ${repo.owner}/${repo.name} and all its scans from this app?`))
              remove.mutate()
          }}
        >
          Delete
        </button>
      </div>
      {repo.description && <p className="muted">{repo.description}</p>}

      <form
        className="row"
        onSubmit={(event) => {
          event.preventDefault()
          start.mutate()
        }}
      >
        <label htmlFor="ref">Branch, tag or commit</label>
        <input
          id="ref"
          className="grow"
          list="branches"
          value={ref}
          onChange={(event) => setRef(event.target.value)}
          required
        />
        <datalist id="branches">
          {branches.data?.branches.map((name) => <option key={name} value={name} />)}
        </datalist>
        <button className="primary" disabled={start.isPending}>
          {start.isPending ? 'Starting…' : runs.data?.length ? 'Scan again' : 'Scan'}
        </button>
      </form>
      {branches.error && (
        <p className="muted">Branch list unavailable: {branches.error.message} You can still type one.</p>
      )}
      {branches.data?.truncated && (
        <p className="muted">Only the first 500 branches are suggested. You can type any name.</p>
      )}
      {error && <p className="error" role="alert">{error.message}</p>}

      {runs.data && runs.data.length > 1 && (
        <p className="row">
          <label htmlFor="history">Scan history</label>
          <select
            id="history"
            value={run?.id}
            onChange={(event) => setParams({ run: event.target.value }, { replace: true })}
          >
            {runs.data.map((r) => (
              <option key={r.id} value={r.id}>
                {new Date(r.created_at).toLocaleString()} · {r.ref} · {r.commit_sha.slice(0, 7)} ·{' '}
                {r.status}
              </option>
            ))}
          </select>
        </p>
      )}

      {run ? (
        <RunView
          repo={repo}
          run={run}
          onCancel={() => cancel.mutate(run.id)}
          cancelling={cancel.isPending || run.cancel_requested}
        />
      ) : (
        runs.data && <p className="muted">Choose a branch and start the first scan.</p>
      )}
    </>
  )
}

const STAGES = {
  listing: 'Listing files',
  downloading: 'Downloading the commit',
  reading: 'Reading files',
  linking: 'Linking calls and imports',
}

interface RunViewProps {
  repo: Repository
  run: Analysis
  onCancel: () => void
  cancelling: boolean
}

function RunView({ repo, run, onCancel, cancelling }: RunViewProps) {
  return (
    <>
      <p className="row revision">
        <span className={`badge ${run.status}`}>{run.status}</span>
        <span>
          {run.ref} at commit{' '}
          <a
            href={`https://github.com/${repo.owner}/${repo.name}/commit/${run.commit_sha}`}
            target="_blank"
            rel="noreferrer"
          >
            <code>{run.commit_sha}</code>
          </a>
        </span>
      </p>

      {isActive(run) && (
        <section className="panel" aria-live="polite">
          <div className="row spread">
            <strong>
              {run.status === 'queued'
                ? 'Waiting for the worker'
                : STAGES[run.stage ?? 'listing']}
              …
            </strong>
            <button onClick={onCancel} disabled={cancelling}>
              {cancelling ? 'Cancelling…' : 'Cancel'}
            </button>
          </div>
          {run.stage === 'reading' ? (
            <progress aria-label="Files read" value={run.files_done} max={run.files_total || 1} />
          ) : (
            <progress aria-label="Working" />
          )}
          {run.files_total > 0 && (
            <span className="muted">
              {count(run.files_done)} of {count(run.files_total)} files
            </span>
          )}
        </section>
      )}

      {run.status === 'failed' && <p className="error" role="alert">{run.error_message}</p>}
      {run.status === 'cancelled' && <p className="muted">This scan was cancelled.</p>}
      {run.status === 'completed' && run.summary && <Results run={run} summary={run.summary} />}
    </>
  )
}

function Results({ run, summary }: { run: Analysis; summary: NonNullable<Analysis['summary']> }) {
  const calls = summary.graph?.calls
  return (
    <>
      <dl className="stats">
        <div><dt>Files found</dt><dd>{count(summary.files_discovered)}</dd></div>
        <div><dt>Read</dt><dd>{count(summary.files_included)}</dd></div>
        <div><dt>Lockfiles</dt><dd>{count(summary.files_metadata)}</dd></div>
        <div><dt>Skipped</dt><dd>{count(summary.files_skipped)}</dd></div>
        {summary.parser_version && (
          <>
            <div><dt>Parsed</dt><dd>{count((summary.files_parsed ?? 0) + (summary.files_partial ?? 0))}</dd></div>
            <div><dt>Symbols</dt><dd>{count(summary.symbols ?? 0)}</dd></div>
            <div>
              <dt>Calls</dt>
              <dd>{count(calls?.total ?? summary.calls ?? 0)}</dd>
            </div>
            <div><dt>Routes</dt><dd>{count(summary.routes ?? 0)}</dd></div>
          </>
        )}
        <div><dt>Source size</dt><dd>{bytes(summary.bytes_included)}</dd></div>
      </dl>

      {calls && calls.total > 0 && (
        <p className="muted">
          Of the calls, {count(calls.resolved)} are linked to a definition in this repository,{' '}
          {count(calls.external)} go to outside code, and {count(calls.unresolved)} could not be
          linked from the source alone.
        </p>
      )}

      {run.warnings.length > 0 && (
        <ul className="warnings">
          {run.warnings.map((warning) => <li key={warning}>{warning}</li>)}
        </ul>
      )}

      {!summary.parser_version && (
        <p className="muted">This scan was made before code parsing existed. Scan again to use it.</p>
      )}
      {summary.parser_version && !summary.graph && (
        <p className="muted">
          This scan was made before calls and imports were linked. Scan again to link them.
        </p>
      )}
      {!!summary.symbols && <CodeSearch key={run.id} runId={run.id} />}

      <div className="columns">
        <section className="panel">
          <h2>Files</h2>
          <FileTree key={run.id} runId={run.id} />
        </section>
        <aside>
          {!!summary.routes && <RouteList runId={run.id} />}
          <section className="panel">
            <h2>Languages</h2>
            <table>
              <thead><tr><th>Language</th><th>Files</th><th>Lines</th></tr></thead>
              <tbody>
                {summary.languages.map((language) => (
                  <tr key={language.name}>
                    <td>{language.name}</td>
                    <td>{count(language.files)}</td>
                    <td>{count(language.lines)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          <section className="panel">
            <h2>Why files were skipped</h2>
            {Object.keys(summary.skip_reasons).length === 0 && <p className="muted">None were.</p>}
            <table>
              <tbody>
                {Object.entries(summary.skip_reasons).map(([key, n]) => (
                  <tr key={key}><td>{reason(key)}</td><td>{count(n)}</td></tr>
                ))}
              </tbody>
            </table>
          </section>
          {summary.manifests.length > 0 && (
            <section className="panel">
              <h2>Project manifests</h2>
              <ul className="manifests">
                {summary.manifests.slice(0, 20).map((path) => (
                  <li key={path}><code>{path}</code></li>
                ))}
              </ul>
              {summary.manifests.length > 20 && (
                <p className="muted">and {count(summary.manifests.length - 20)} more</p>
              )}
            </section>
          )}
        </aside>
      </div>
    </>
  )
}
