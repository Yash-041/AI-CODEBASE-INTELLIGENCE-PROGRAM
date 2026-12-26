import { FolderSearch } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import type { Analysis, Repository } from './api'
import { Empty, Failure, Skeleton } from './ui'
import { useWorkspace } from './workspace'

/** Shows its content once there is a finished scan with links, and says what is missing otherwise. */
export function NeedsScan({ children }: {
  children: (run: Analysis, repo: Repository, to: (section?: string, query?: string) => string) => ReactNode
}) {
  const { run, runs, repo, error, to } = useWorkspace()
  if (error) return <div className="page"><Failure error={error} /></div>
  if (!repo || !runs) return <div className="page"><Skeleton rows={4} height={24} /></div>
  if (!run?.summary?.graph)
    return (
      <Empty
        icon={FolderSearch} title={run ? 'This scan is from an older version' : 'There is no finished scan to show'}
        action={<Link className="button primary" to={`/repositories/${repo.id}`}>Go to the overview</Link>}
      >
        {run ? 'Scan the repository again to link its calls and imports.' : 'Scan the repository first. It takes from a few seconds to a few minutes.'}
      </Empty>
    )
  return children(run, repo, to)
}
