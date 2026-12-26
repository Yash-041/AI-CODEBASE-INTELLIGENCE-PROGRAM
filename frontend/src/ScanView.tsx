import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check } from 'lucide-react'
import { useEffect, useMemo, useRef } from 'react'
import { api, type Activity, type Analysis, type Repository } from './api'
import { count, plural, STAGES } from './format'
import { BusyButton, Num } from './ui'
import LatticeLoader from './vendor/LatticeLoader'
import './vendor/ui-generation.css'

const STEPS = Object.keys(STAGES) as (keyof typeof STAGES)[]
const EXPLAIN: Record<string, string> = {
  listing: 'GitHub lists every file of the commit, and the rules decide which ones are worth reading',
  downloading: 'One archive of the commit, read as a stream. Nothing is unpacked or run',
  reading: 'Languages, functions, classes, routes, imports and calls, file by file',
  linking: 'Each call and import is followed to the definition it means',
}
const MOST_CELLS = 600

/** What the scanner is doing right now. Every number comes from the running scan. */
export function ScanView({ repo, run }: { repo: Repository; run: Analysis }) {
  const client = useQueryClient()
  const cancel = useMutation({
    mutationFn: () => api.cancel(run.id),
    onSettled: () => client.invalidateQueries({ queryKey: ['analyses', repo.id] }),
  })
  const at = run.status === 'queued' ? -1 : STEPS.indexOf(run.stage ?? 'listing')
  const activity = useQuery({
    queryKey: ['activity', run.id], queryFn: () => api.activity(run.id), refetchInterval: 1000, enabled: at >= 2,
  })
  return (
    <div className="scan">
      <header className="scan-head">
        <div>
          <LatticeLoader label={at < 0 ? 'Waiting for the scanner' : STAGES[STEPS[at]]} pattern="snake" grid={3} fontSize={15} cellSize={5} showTimer={false} />
          <p className="muted">
            {at < 0 ? 'Scans run one after another; this one is next in line' : EXPLAIN[STEPS[at]]}
          </p>
        </div>
        <BusyButton busy={cancel.isPending || run.cancel_requested} onClick={() => cancel.mutate()}>Cancel</BusyButton>
      </header>
      {cancel.error && <p className="error" role="alert">{cancel.error.message}</p>}

      <div className="scan-body">
        <ol className="scan-steps">
          <Step state="done" title="Repository connected" note={`${run.ref} at ${run.commit_sha.slice(0, 7)}`} />
          {STEPS.map((name, i) => (
            <Step
              key={name} state={i < at ? 'done' : i === at ? 'now' : 'next'} title={STAGES[name]}
              note={
                name === 'listing' && run.files_total ? plural(run.files_total, 'file')
                  : name === 'reading' && i <= at ? `${count(run.files_done)} of ${count(run.files_total)}` : ''
              }
            />
          ))}
          <Step state="next" title="Drawing the architecture" note="" />
        </ol>
        <FileField run={run} active={at >= 2} />
        <Feed activity={activity.data} />
      </div>
    </div>
  )
}

function Step({ state, title, note }: { state: 'done' | 'now' | 'next'; title: string; note: string }) {
  return (
    <li data-state={state} aria-current={state === 'now' ? 'step' : undefined}>
      <span className="scan-mark">{state === 'done' && <Check aria-hidden="true" />}</span>
      <span>{title}</span>
      <span className="muted num">{note}</span>
    </li>
  )
}

/** One square for each file, filled once the file has been read. */
function FileField({ run, active }: { run: Analysis; active: boolean }) {
  const box = useRef<HTMLDivElement>(null)
  const each = Math.max(1, Math.ceil(run.files_total / MOST_CELLS))
  const cells = Math.ceil(run.files_total / each)
  const done = Math.floor(run.files_done / each)
  useEffect(() => {
    if (!active || !box.current) return
    let stop = () => {}
    let gone = false
    import('./vendor/ui-generation.js').then(({ scan }) => {
      if (!gone && box.current) stop = scan(box.current, { tags: false, dust: 0.4 }).cancel
    }, () => {}) // only decoration
    return () => {
      gone = true
      stop()
    }
  }, [active])
  const squares = useMemo(
    () => Array.from({ length: cells }, (_, i) => <i key={i} data-read={i < done} style={{ transitionDelay: `${(i % 24) * 12}ms` }} />),
    [cells, done],
  )
  return (
    <div className="scan-field" ref={box}>
      <div className="row spread-row">
        <h2><Num value={run.files_done} /> <span className="muted">of {count(run.files_total)} files read</span></h2>
        {each > 1 && <span className="muted">One square is {each} files</span>}
      </div>
      <div
        className="cells" role="progressbar" aria-label="Files read"
        aria-valuemin={0} aria-valuemax={run.files_total || 1} aria-valuenow={run.files_done}
      >
        {squares}
      </div>
    </div>
  )
}

function Feed({ activity }: { activity?: Activity }) {
  const total = activity?.languages.reduce((sum, l) => sum + l.files, 0) || 1
  return (
    <div className="scan-side">
      <dl className="scan-counts">
        <div><dt>Functions and classes</dt><dd><Num value={activity?.symbols ?? 0} /></dd></div>
        <div><dt>API routes</dt><dd><Num value={activity?.routes ?? 0} /></dd></div>
      </dl>
      {!!activity?.languages.length && (
        <div className="fresh">
          <h3>Languages so far</h3>
          <ul className="ranked">
            {activity.languages.slice(0, 5).map((l) => (
              <li key={l.name}><span>{l.name}</span><span className="muted num">{count(l.files)}</span>
                <i style={{ '--share': l.files / total } as React.CSSProperties} /></li>
            ))}
          </ul>
        </div>
      )}
      {!!activity?.recent.length && (
        <div>
          <h3>Just read</h3>
          <ul className="feed">
            {activity.recent.slice(0, 8).map((f) => (
              <li key={f.path}><div>
                <span className="mono">{f.path}</span>
                <span className="muted num">{f.symbols ? plural(f.symbols, 'definition') : plural(f.lines ?? 0, 'line')}</span>
              </div></li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
