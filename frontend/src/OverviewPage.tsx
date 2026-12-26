import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, FolderSearch, RotateCw, Trash2 } from 'lucide-react'
import { lazy, Suspense, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, isActive, PACKAGES_LIMIT, type Analysis, type Architecture, type Layer, type Repository, type Summary } from './api'
import { bytes, count, LAYERS, plural, reason, when } from './format'
import { Status } from './icons'
import { Reveal } from './Reveal'
import { ScanForm } from './ScanForm'
import { ScanView } from './ScanView'
import { BusyButton, Dialog, Empty, Failure, Skeleton } from './ui'
import { firstMapQuery, forget, packagesQuery, useKeyFiles, useWorkspace } from './workspace'

// Loaded on demand: it needs the layout engine of the map.
const MapPreview = lazy(() => import('./MapPreview'))

export function OverviewPage() {
  const id = useParams().id!
  const work = useWorkspace()
  if (work.error) return <div className="page"><Failure error={work.error} /></div>
  if (!work.repo || !work.runs) return <div className="page"><Skeleton rows={4} height={32} /></div>
  return <Overview key={id} repo={work.repo} run={work.current} to={work.to} />
}

function Overview({ repo, run, to }: { repo: Repository; run?: Analysis; to: (section?: string, query?: string) => string }) {
  const [scanning, setScanning] = useState(false)
  // The map draws itself once, when the scan that the reader has been watching finishes.
  const [watched, setWatched] = useState('')
  const active = isActive(run)
  if (active && watched !== run!.id) setWatched(run!.id)
  const packages = useQuery({ ...packagesQuery(run?.id ?? ''), enabled: run?.status === 'completed' && !!run.summary?.graph })
  const frameworks = packages.data?.filter((p) => p.framework).map((p) => p.framework!) ?? []

  return (
    <div className="page">
      <title>{`${repo.owner}/${repo.name}`}</title>
      <header className="page-head">
        <div>
          <h1><a className="plain" href={`https://github.com/${repo.owner}/${repo.name}`} target="_blank" rel="noreferrer">
            <span className="owner">{repo.owner}/</span>{repo.name}</a></h1>
          {repo.description && <p>{repo.description}</p>}
          {run && !active && (
            <p className="row wrap">
              <Status run={run} />
              <span>{when(run.created_at)}, <span className="mono">{run.ref}</span> at <span className="mono">{run.commit_sha.slice(0, 7)}</span></span>
            </p>
          )}
        </div>
        {!active && (
          <div className="row wrap">
            <button className="button" onClick={() => setScanning(true)}><RotateCw aria-hidden="true" />{run ? 'Scan again' : 'Scan'}</button>
            {run?.status === 'completed' && (
              <Link className="button primary" to={to('impact')}>Check a change <ArrowRight aria-hidden="true" /></Link>
            )}
          </div>
        )}
      </header>
      <Dialog open={scanning} onClose={() => setScanning(false)} title={`Scan ${repo.name}`}>
        <ScanForm repo={repo} onStart={() => setScanning(false)} />
      </Dialog>

      {!run && <Empty icon={FolderSearch} title="Not scanned yet" action={<button className="button primary" onClick={() => setScanning(true)}>Scan it now</button>} />}
      {run && active && <ScanView repo={repo} run={run} />}
      {run?.status === 'failed' && <Failure error={new Error(run.error_message ?? 'The scan failed.')} retry={() => setScanning(true)} />}
      {run?.status === 'cancelled' && <Empty icon={FolderSearch} title="This scan was cancelled">Nothing from it was kept.</Empty>}
      {run?.status === 'completed' && run.summary && (
        <Results
          key={run.id} run={run} summary={run.summary} to={to} justDone={watched === run.id}
          frameworks={frameworks} packages={packages.data}
        />
      )}
      <Remove repo={repo} />
    </div>
  )
}

/** The scan writes "2 file(s) … were"; people do not. */
function warning(text: string): string {
  const [, n, word, rest] = /^(\d+) (\w+)\(s\)(.*)$/.exec(text) ?? []
  if (!n) return text
  return plural(Number(n), word) + (n === '1' ? rest.replace(' were ', ' was ').replace(' look ', ' looks ') : rest)
}

function Results({ run, summary, to, justDone, frameworks, packages }: {
  run: Analysis
  summary: Summary
  to: (section?: string, query?: string) => string
  justDone: boolean
  frameworks: string[]
  packages?: { name: string; files: number }[]
}) {
  const map = useQuery({ ...firstMapQuery(run.id), enabled: !!summary.graph })
  const calls = summary.graph?.calls
  const languages = [...summary.languages].sort((a, b) => b.lines - a.lines)
  const lines = languages.reduce((sum, l) => sum + l.lines, 0)
  const skipped = Object.entries(summary.skip_reasons).map(([key, n]) => `${count(n)} ${reason(key)}`)
  return (
    <>
      {run.warnings.length > 0 && <ul className="warnings">{run.warnings.map((w) => <li key={w}>{warning(w)}</li>)}</ul>}
      {!summary.graph && (
        <p className="warnings">This scan was made by an older version. Scan again to get the map, flows and impact.</p>
      )}

      <dl className="stats">
        <Stat name="Files" value={count(summary.files_discovered)} note={`${count(summary.files_included)} read, ${bytes(summary.bytes_included)}`} />
        <Stat name="Code modules" value={count(summary.files_parsed ?? 0)} note={plural(lines, 'line')} />
        <Stat name="Functions and classes" value={count(summary.symbols ?? 0)} note={summary.routes ? plural(summary.routes, 'API route') : 'No API routes found'} />
        <Stat
          name="Outside packages" value={packages ? `${count(packages.length)}${packages.length === PACKAGES_LIMIT ? '+' : ''}` : '–'}
          note={frameworks.slice(0, 3).join(', ') || 'No known framework'}
        />
      </dl>

      {summary.graph && (
        <section className="panel map-panel">
          <div className="panel-head">
            <h2>Architecture</h2>
            <Link className="button small" to={to('architecture')}>Explore the map <ArrowRight aria-hidden="true" /></Link>
          </div>
          {map.isPending && <div className="preview"><Skeleton rows={1} height={280} /></div>}
          {map.error && <Failure error={map.error} />}
          {map.data?.nodes.length === 0 && (
            <p className="muted pad">This scan found no code the map can draw. Notebooks, documents, settings and data files are not on it.</p>
          )}
          {!!map.data?.nodes.length && (
            <>
              <Reveal play={justDone}>
                <Suspense fallback={<div className="preview"><Skeleton rows={1} height={280} /></div>}>
                  <MapPreview data={map.data} to={to('architecture')} />
                </Suspense>
              </Reveal>
              <Layers map={map.data} />
            </>
          )}
        </section>
      )}

      <div className="overview-grid">
        {!!map.data?.nodes.length && <KeyFiles run={run} to={to} />}
        <Card title="Languages" note="By lines of code">
          <Ranked items={languages.slice(0, 6).map((l) => ({ key: l.name, text: l.name, n: l.lines, note: `${share(l.lines, lines)}` }))} />
        </Card>
        {!!packages?.length && (
          <Card title="Built with" note="Files that import it">
            <Ranked mono items={[...packages].sort((a, b) => b.files - a.files).slice(0, 6).map((p) => ({ key: p.name, text: p.name, n: p.files, note: count(p.files) }))} />
          </Card>
        )}
        {!!calls?.total && (
          <Card title="How far the code could be followed" note={plural(calls.total, 'call')}>
            <div className="split" aria-hidden="true">
              <span className="linked" style={{ flexGrow: calls.resolved }} />
              <span className="external" style={{ flexGrow: calls.external }} />
              <span className="unlinked" style={{ flexGrow: calls.unresolved }} />
            </div>
            <ul className="split-key">
              <li><i className="linked" />Linked inside the repository<span className="num">{share(calls.resolved, calls.total)}</span></li>
              <li><i className="external" />Goes to a package or built-in<span className="num">{share(calls.external, calls.total)}</span></li>
              <li><i className="unlinked" />The source does not say<span className="num">{share(calls.unresolved, calls.total)}</span></li>
            </ul>
          </Card>
        )}
      </div>

      {(skipped.length > 0 || !!summary.files_failed || !!summary.files_partial) && (
        <p className="muted footnote">
          {skipped.length > 0 && <>Not read: {skipped.join(', ')}. </>}
          {!!summary.files_metadata && <>{plural(summary.files_metadata, 'lockfile')} listed only. </>}
          {!!summary.files_failed && <>{plural(summary.files_failed, 'code file')} could not be parsed. </>}
          {!!summary.files_partial && <>{plural(summary.files_partial, 'code file')} could be parsed only in part. </>}
          <Link to={to('code')}>See every file</Link>
        </p>
      )}
    </>
  )
}

const share = (n: number, total: number) => {
  const percent = (n / (total || 1)) * 100
  return percent > 0 && percent < 1 ? '<1%' : `${Math.round(percent)}%`
}

const Stat = ({ name, value, note }: { name: string; value: string; note: string }) => (
  <div><dt>{name}</dt><dd><strong>{value}</strong><span className="muted">{note}</span></dd></div>
)

function Card({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section>
      <div className="section-head"><h2>{title}</h2>{note && <span className="muted">{note}</span>}</div>
      {children}
    </section>
  )
}

function Ranked({ items, mono }: { items: { key: string; text: string; n: number; note: string }[]; mono?: boolean }) {
  const most = Math.max(1, ...items.map((i) => i.n))
  return (
    <ul className="ranked">
      {items.map((item) => (
        <li key={item.key}>
          <span className={mono ? 'mono' : ''}>{item.text}</span><span className="muted num">{item.note}</span>
          <i style={{ '--share': item.n / most } as React.CSSProperties} />
        </li>
      ))}
    </ul>
  )
}

function Layers({ map }: { map: Architecture }) {
  const layers = (Object.keys(LAYERS) as Layer[]).filter((layer) => map.layers[layer])
  return (
    <div className="layers">
      <div className="split" aria-hidden="true">
        {layers.map((l) => <span key={l} className={`layer-${l}`} style={{ flexGrow: map.layers[l] }} />)}
      </div>
      <ul>
        {layers.map((l) => (
          <li key={l}><span className={`dot layer-${l}`} aria-hidden="true" />{LAYERS[l]} <span className="muted num">{count(map.layers[l]!)}</span></li>
        ))}
        <li className="muted">{plural(map.files_on_map, 'file')} on the map</li>
      </ul>
    </div>
  )
}

function KeyFiles({ run, to }: { run: Analysis; to: (section?: string, query?: string) => string }) {
  const files = useKeyFiles(run.id, 6)
  if (!files.length) return null
  return (
    <Card title="Change these with care" note="The most connected files">
      <ul className="key-files">
        {files.map((f) => (
          <li key={f.file_id}>
            <Link className="plain mono" to={`/files/${f.file_id}`}>
              <span className="owner">{f.path.slice(0, f.path.lastIndexOf('/') + 1)}</span>{f.path.split('/').at(-1)}
            </Link>
            <Link className="muted" to={to('impact', `at=${f.file_id}`)}>{plural(f.links, 'link')}<span className="sr-only">, check the impact</span></Link>
          </li>
        ))}
      </ul>
    </Card>
  )
}

function Remove({ repo }: { repo: Repository }) {
  const [asking, setAsking] = useState(false)
  const client = useQueryClient()
  const navigate = useNavigate()
  const remove = useMutation({
    mutationFn: () => api.remove(repo.id),
    onSuccess: () => {
      forget(repo.id)
      navigate('/repositories')
      client.removeQueries({ queryKey: ['repository', repo.id] })
      client.invalidateQueries({ queryKey: ['repositories'] })
    },
  })
  return (
    <footer className="page-foot">
      <button className="link danger row" onClick={() => setAsking(true)}><Trash2 aria-hidden="true" />Remove this repository</button>
      <Dialog open={asking} onClose={() => setAsking(false)} title={`Remove ${repo.owner}/${repo.name}?`}>
        <p className="dim">All of its scans are deleted from this app. Nothing changes on GitHub.</p>
        {remove.error && <Failure error={remove.error} />}
        <div className="actions">
          <button className="button" onClick={() => setAsking(false)}>Keep it</button>
          <BusyButton className="danger" busy={remove.isPending} onClick={() => remove.mutate()}>Remove</BusyButton>
        </div>
      </Dialog>
    </footer>
  )
}
