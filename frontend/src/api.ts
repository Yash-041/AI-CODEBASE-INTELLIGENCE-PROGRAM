export type RunStatus = 'queued' | 'scanning' | 'completed' | 'failed' | 'cancelled'

export interface LanguageStats {
  name: string
  files: number
  bytes: number
  lines: number
  parser_planned: boolean
}

export interface Summary {
  files_discovered: number
  files_included: number
  files_metadata: number
  files_skipped: number
  bytes_included: number
  skip_reasons: Record<string, number>
  languages: LanguageStats[]
  manifests: string[]
}

export interface Analysis {
  id: string
  repository_id: string
  ref: string
  commit_sha: string
  status: RunStatus
  stage: 'listing' | 'downloading' | 'reading' | 'saving' | null
  cancel_requested: boolean
  files_total: number
  files_done: number
  summary: Summary | null
  warnings: string[]
  error_message: string | null
  created_at: string
}

export interface Repository {
  id: string
  owner: string
  name: string
  default_branch: string
  description: string | null
  latest_analysis: Analysis | null
  requested_ref?: string | null
}

export interface TreeNode {
  name: string
  path: string
  type: 'directory' | 'file'
  status: 'included' | 'metadata' | 'skipped' | null
  skip_reason: string | null
  language: string | null
  size: number
  line_count: number | null
  file_count: number
  included_count: number
}

async function request<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api/v1${path}`, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new Error('Could not reach the server.')
  }
  if (response.status === 204) return undefined as T
  const data = await response.json().catch(() => null)
  if (!response.ok || data === null) {
    throw new Error(data?.error?.message ?? 'The API is not responding. Check that it is running.')
  }
  return data as T
}

export const api = {
  repositories: () => request<Repository[]>('/repositories'),
  repository: (id: string) => request<Repository>(`/repositories/${id}`),
  connect: (url: string) => request<Repository>('/repositories', 'POST', { url }),
  remove: (id: string) => request<void>(`/repositories/${id}`, 'DELETE'),
  branches: (id: string) =>
    request<{ branches: string[]; truncated: boolean }>(`/repositories/${id}/branches`),
  analyses: (id: string) => request<Analysis[]>(`/repositories/${id}/analyses`),
  start: (id: string, ref: string) =>
    request<Analysis>(`/repositories/${id}/analyses`, 'POST', { ref }),
  cancel: (id: string) => request<Analysis>(`/analyses/${id}/cancel`, 'POST'),
  tree: (id: string, path: string) =>
    request<{ children: TreeNode[] }>(`/analyses/${id}/tree?path=${encodeURIComponent(path)}`),
}

export const isActive = (run: Analysis | null | undefined) =>
  run?.status === 'queued' || run?.status === 'scanning'
