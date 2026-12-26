import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, isActive } from './api'

export function HomePage() {
  const [url, setUrl] = useState('')
  const navigate = useNavigate()
  const client = useQueryClient()
  const repositories = useQuery({
    queryKey: ['repositories'],
    queryFn: api.repositories,
    refetchInterval: (query) =>
      query.state.data?.some((repo) => isActive(repo.latest_analysis)) ? 2000 : false,
  })
  const connect = useMutation({
    mutationFn: api.connect,
    onSuccess: (repo) => {
      client.invalidateQueries({ queryKey: ['repositories'] })
      const ref = repo.requested_ref ? `?ref=${encodeURIComponent(repo.requested_ref)}` : ''
      navigate(`/repositories/${repo.id}${ref}`)
    },
  })

  return (
    <>
      <h1>Connect a repository</h1>
      <p className="muted">Paste the address of a public GitHub repository.</p>
      <form
        className="row"
        onSubmit={(event) => {
          event.preventDefault()
          connect.mutate(url)
        }}
      >
        <input
          className="grow"
          aria-label="Repository URL"
          placeholder="https://github.com/owner/repo"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
          required
          autoFocus
        />
        <button className="primary" disabled={connect.isPending}>
          {connect.isPending ? 'Connecting…' : 'Connect'}
        </button>
      </form>
      {connect.error && <p className="error" role="alert">{connect.error.message}</p>}

      <h2>Your repositories</h2>
      {repositories.isPending && <p className="muted">Loading…</p>}
      {repositories.error && <p className="error" role="alert">{repositories.error.message}</p>}
      {repositories.data?.length === 0 && <p className="muted">Nothing connected yet.</p>}
      <ul className="cards">
        {repositories.data?.map((repo) => (
          <li key={repo.id}>
            <Link to={`/repositories/${repo.id}`}>
              <strong>{repo.owner}/{repo.name}</strong>
              <span className="muted">{repo.description}</span>
            </Link>
            <span className={`badge ${repo.latest_analysis?.status ?? ''}`}>
              {repo.latest_analysis?.status ?? 'not scanned'}
            </span>
          </li>
        ))}
      </ul>
    </>
  )
}
