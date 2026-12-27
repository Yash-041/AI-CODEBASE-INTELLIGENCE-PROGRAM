import { useQuery } from '@tanstack/react-query'
import { FolderGit2, Plus } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { Repository } from './api'
import { count, plural, STAGES, when } from './format'
import { Status } from './icons'
import { seen } from './motion'
import { Empty, Failure, Skeleton } from './ui'
import { repositoriesQuery } from './workspace'

export function RepositoriesPage() {
  const all = useQuery(repositoriesQuery)
  const connect = <Link className="button primary" to="/"><Plus aria-hidden="true" />Connect a repository</Link>
  return (
    <div className="page">
      <title>Repositories</title>
      <header className="page-head">
        <div><h1>Repositories</h1><p>Each one is scanned at a fixed commit, so its map never shifts under you.</p></div>
        {!!all.data?.length && connect}
      </header>
      {all.isPending && <Skeleton rows={4} height={56} />}
      {all.error && <Failure error={all.error} retry={() => all.refetch()} />}
      {all.data?.length === 0 && (
        <Empty icon={FolderGit2} title="Nothing connected yet" action={connect}>
          Connect a public GitHub repository to get its map, its execution flows and what each change reaches.
        </Empty>
      )}
      {!!all.data?.length && <ul className="repos cascade" ref={seen}>{all.data.map((repo) => <Row key={repo.id} repo={repo} />)}</ul>}
    </div>
  )
}

function Row({ repo }: { repo: Repository }) {
  const run = repo.latest_analysis
  const summary = run?.status === 'completed' ? run.summary : null
  const lines = summary?.languages.reduce((sum, l) => sum + l.lines, 0) || 1
  const main = [...(summary?.languages ?? [])].sort((a, b) => b.lines - a.lines).slice(0, 2)
  return (
    <li>
      <div className="repo-name">
        <Link className="mono" to={`/repositories/${repo.id}`}><span className="owner">{repo.owner}/</span>{repo.name}</Link>
        {repo.description && <span className="muted">{repo.description}</span>}
      </div>
      <div>
        {summary ? (
          <>
            {main.map((l) => `${l.name} ${Math.round((l.lines / lines) * 100)}%`).join(', ')}
            <span className="muted block">
              {plural(summary.files_discovered, 'file')}{!!summary.routes && `, ${plural(summary.routes, 'route')}`}
            </span>
          </>
        ) : (
          <span className="muted">
            {run?.status === 'scanning' && STAGES[run.stage ?? 'listing']}
            {run?.stage === 'reading' && `, ${count(run.files_done)} of ${count(run.files_total)}`}
          </span>
        )}
      </div>
      <div><Status run={run} />{run && <span className="muted block">{when(run.created_at)}</span>}</div>
    </li>
  )
}
