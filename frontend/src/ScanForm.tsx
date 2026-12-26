import { useQuery } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { api, type Repository } from './api'
import { BusyButton } from './ui'
import { useStartScan } from './workspace'

/** Scans any branch, tag or commit of a connected repository. */
export function ScanForm({ repo, onStart }: { repo: Repository; onStart?: () => void }) {
  const id = useId()
  const [ref, setRef] = useState(repo.latest_analysis?.ref ?? repo.default_branch)
  const branches = useQuery({
    queryKey: ['branches', repo.id], queryFn: () => api.branches(repo.id), staleTime: 60_000,
  })
  const start = useStartScan()
  return (
    <form
      className="scan-form"
      onSubmit={(event) => {
        event.preventDefault()
        start.mutate({ id: repo.id, ref }, { onSuccess: onStart })
      }}
    >
      <label htmlFor={id}>Branch, tag or commit</label>
      <div className="row">
        <input id={id} className="mono" list={`${id} list`} value={ref} onChange={(e) => setRef(e.target.value)} required />
        <BusyButton className="primary" busy={start.isPending}>Scan</BusyButton>
      </div>
      <datalist id={`${id} list`}>
        {branches.data?.branches.map((name) => <option key={name} value={name} />)}
      </datalist>
      {start.error && <p className="error" role="alert">{start.error.message}</p>}
      {branches.error && <p className="muted">Branches could not be listed: {branches.error.message} You can still type a name.</p>}
      {branches.data?.truncated && <p className="muted">Only the first 500 branches are suggested.</p>}
    </form>
  )
}
