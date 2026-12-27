import { queryOptions, useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useLocation, useMatch, useNavigate, useSearchParams } from 'react-router-dom'
import { api, isActive, type Analysis, type MapDetails } from './api'

export const repositoriesQuery = queryOptions({
  queryKey: ['repositories'],
  queryFn: api.repositories,
  refetchInterval: (query) =>
    query.state.data?.some((repo) => isActive(repo.latest_analysis)) ? 2000 : false,
})
const repositoryQuery = (id: string) =>
  queryOptions({ queryKey: ['repository', id], queryFn: () => api.repository(id), enabled: !!id })
const runsQuery = (id: string) =>
  queryOptions({
    queryKey: ['analyses', id],
    queryFn: () => api.analyses(id),
    enabled: !!id,
    refetchInterval: (query) => (query.state.data?.some(isActive) ? 1000 : false),
  })

export const aiQuery = queryOptions({ queryKey: ['ai'], queryFn: api.ai, staleTime: 60_000 })

// A finished scan never changes, so everything read from one is kept.
export const fileQuery = (id: string) =>
  queryOptions({ queryKey: ['file', id], queryFn: () => api.file(id), enabled: !!id, staleTime: Infinity })
export const symbolQuery = (id: string) =>
  queryOptions({ queryKey: ['symbol', id], queryFn: () => api.symbol(id), enabled: !!id, staleTime: Infinity })
export const dependentsQuery = (id: string) =>
  queryOptions({
    queryKey: ['dependents', id], queryFn: () => api.dependents(id), enabled: !!id, staleTime: Infinity,
    retry: false, // scans made before the graph existed have none
  })
export const outgoingQuery = (id: string) =>
  queryOptions({
    queryKey: ['outgoing', id], queryFn: () => api.outgoing(id), enabled: !!id, staleTime: Infinity, retry: false,
  })
export const impactQuery = (id: string, depth: number) =>
  queryOptions({
    queryKey: ['impact', id, depth], queryFn: () => api.impact(id, depth), enabled: !!id, staleTime: Infinity,
  })
export const packagesQuery = (runId: string) =>
  queryOptions({ queryKey: ['packages', runId], queryFn: () => api.packages(runId), staleTime: Infinity })
export const systemQuery = (runId: string) =>
  queryOptions({ queryKey: ['system', runId], queryFn: () => api.system(runId), staleTime: Infinity })
export const routesQuery = (runId: string) =>
  queryOptions({ queryKey: ['routes', runId], queryFn: () => api.routes(runId), staleTime: Infinity })
export const firstMapQuery = (runId: string) =>
  queryOptions({
    queryKey: ['architecture', runId, null, null],
    queryFn: () => api.architecture(runId, null, null),
    staleTime: Infinity,
  })

/** The files with the most links, which are the ones worth checking before a change. */
export function useKeyFiles(runId: string, most: number): MapDetails['key_files'] {
  const map = useQuery({ ...firstMapQuery(runId), enabled: !!runId })
  const tops = (map.data?.nodes ?? [])
    .filter((n) => n.parent === null && n.files > 0).sort((a, b) => b.files - a.files).slice(0, 4)
  return useQueries({
    queries: tops.map((n) => ({
      queryKey: ['map-details', runId, n.id, null],
      queryFn: () => api.mapDetails(runId, n.id, null),
      staleTime: Infinity,
    })),
    combine: (all) =>
      all.flatMap((r) => r.data?.key_files ?? []).sort((a, b) => b.links - a.links)
        .filter((f, i, list) => list.findIndex((o) => o.file_id === f.file_id) === i).slice(0, most),
  })
}

const LAST = 'codereveal:repository'
export const remember = (id: string) => localStorage.setItem(LAST, id)
export const forget = (id: string) => {
  if (localStorage.getItem(LAST) === id) localStorage.removeItem(LAST)
}

/** The repository and scan that the address is about, or else the repository opened last. */
export function useWorkspace() {
  const inAddress = useMatch('/repositories/:id/*')?.params.id
  const fileId = useMatch('/files/:id')?.params.id ?? ''
  const [params] = useSearchParams()
  const file = useQuery(fileQuery(fileId))
  const id = inAddress ?? file.data?.repository_id ?? (fileId ? '' : (localStorage.getItem(LAST) ?? ''))
  const repository = useQuery(repositoryQuery(id))
  const runs = useQuery(runsQuery(id))
  const wanted = (inAddress && params.get('run')) || file.data?.analysis_run_id
  const newest = runs.data?.find((r) => r.status === 'completed')
  const chosen = wanted ? runs.data?.find((r) => r.id === wanted) : undefined
  const run = wanted ? (chosen?.status === 'completed' ? chosen : undefined) : newest
  const suffix = run && run !== newest ? `?run=${run.id}` : ''
  return {
    id,
    remembered: !inAddress && !fileId,
    repo: repository.data,
    runs: runs.data,
    error: repository.error ?? runs.error,
    /** The finished scan whose code is on screen. */
    run,
    /** The scan the overview is about, which may still be running or have failed. */
    current: wanted ? chosen : runs.data?.[0],
    /** Links to a section of this repository that stay on the same scan. */
    to: (section = '', query = '') =>
      `/repositories/${id}${section && `/${section}`}${suffix}${query && (suffix ? `&${query}` : `?${query}`)}`,
  }
}

type Work = ReturnType<typeof useWorkspace>
const viewKey = (work: Work, section: string) => `codereveal:view:${work.run?.id}:${section}`

/** Remembers what a section shows, so that going back to it shows the same again. */
export function useViewKeeper(work: Work, section: string) {
  const { pathname, search, hash } = useLocation()
  const params = new URLSearchParams(search)
  params.delete('run')
  params.delete('q') // a question on its way to the Assistant
  const view = pathname.startsWith('/files/') ? pathname + hash : params.toString()
  const key = section && !work.remembered && work.run ? viewKey(work, section) : ''
  useEffect(() => {
    if (key) sessionStorage.setItem(key, view)
  }, [key, view])
}

/** The address of a section as it was left. */
export function lastView(work: Work, section: string): string {
  const view = sessionStorage.getItem(viewKey(work, section)) ?? ''
  return view.startsWith('/files/') ? view : work.to(section, view)
}

export function useStartScan() {
  const client = useQueryClient()
  const navigate = useNavigate()
  return useMutation({
    mutationFn: ({ id, ref }: { id: string; ref: string }) => api.start(id, ref),
    onSuccess: (run: Analysis) => {
      client.setQueryData<Analysis[]>(['analyses', run.repository_id], (old) => [
        run, ...(old ?? []).filter((r) => r.id !== run.id),
      ])
      navigate(`/repositories/${run.repository_id}`)
    },
    onSettled: (_data, _error, { id }) => {
      client.invalidateQueries({ queryKey: ['analyses', id] })
      client.invalidateQueries({ queryKey: ['repositories'] })
    },
  })
}

/** Connects a repository and scans it, unless there is already a scan to show. */
export function useConnect() {
  const client = useQueryClient()
  const navigate = useNavigate()
  return useMutation({
    mutationFn: async (url: string) => {
      const repo = await api.connect(url)
      const latest = repo.latest_analysis
      const known = latest?.status === 'completed' || isActive(latest)
      if (!known || (repo.requested_ref && repo.requested_ref !== latest?.ref))
        await api.start(repo.id, repo.requested_ref ?? repo.default_branch)
      return repo
    },
    onSuccess: (repo) => {
      client.invalidateQueries({ queryKey: ['analyses', repo.id] })
      navigate(`/repositories/${repo.id}`)
    },
    onSettled: () => client.invalidateQueries({ queryKey: ['repositories'] }),
  })
}
