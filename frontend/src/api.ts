export type RunStatus = 'queued' | 'scanning' | 'completed' | 'failed' | 'cancelled'

export interface LanguageStats {
  name: string
  files: number
  bytes: number
  lines: number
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
  // Missing on scans made before the parser existed.
  parser_version?: string
  files_parsed?: number
  files_partial?: number
  files_failed?: number
  symbols?: number
  imports?: number
  calls?: number
  routes?: number
  // Missing on scans made before the relationship graph existed.
  graph?: {
    calls: { total: number; resolved: number; external: number; unresolved: number }
  }
}

export interface Analysis {
  id: string
  repository_id: string
  ref: string
  commit_sha: string
  status: RunStatus
  stage: 'listing' | 'downloading' | 'reading' | 'linking' | null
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

export interface CodeSymbol {
  id: string
  file_id: string
  parent_id: string | null
  kind: 'class' | 'function' | 'method' | 'interface' | 'type' | 'enum' | 'namespace'
  name: string
  qualified_name: string
  start_line: number
  end_line: number
  signature: string
  docstring: string | null
  details: { component?: boolean; exported?: boolean }
}

export interface SymbolHit extends CodeSymbol {
  path: string
}

export interface SymbolDetail extends SymbolHit {
  calls: CallSite[]
}

export interface GraphNode {
  id: string
  kind: string
  name: string
  file_id: string | null
  path: string | null
  start_line: number | null
  end_line: number | null
}

export type Resolution = 'resolved' | 'external' | 'unresolved'

export interface CallSite {
  // "ref" is a function passed as a value, not called.
  kind: 'call' | 'new' | 'jsx' | 'ref'
  callee: string
  line: number
  resolution: Resolution | null
  detail: string | null
  target: GraphNode | null
}

export interface Relationship {
  type: string
  confidence: number
  occurrences: number
  evidence: { line: number; rule: string }[]
  node: GraphNode
}

export interface RelationshipGroup {
  type: string
  total: number
  items: Relationship[]
}

export interface ImportFact {
  module: string
  name: string | null
  alias: string | null
  level: number
  line: number
  resolution: Resolution | null
  detail: string | null
  target_id: string | null
}

export interface Route {
  id: string
  file_id: string
  handler_id: string | null
  framework: string | null
  method: string
  prefix: string
  path: string | null
  handler: string
  line: number
  full_paths: { path: string; complete: boolean; via: { file: string; line: number }[] }[]
}

export interface RouteHit extends Route {
  file_path: string
}

export interface FileDetail {
  id: string
  analysis_run_id: string
  repository_id: string
  repository: string
  commit_sha: string
  path: string
  status: 'included' | 'metadata' | 'skipped'
  skip_reason: string | null
  language: string | null
  size: number
  line_count: number | null
  parse_status: 'parsed' | 'partial' | 'failed' | null
  parse_error: string | null
  redactions: number
  content: string | null
  symbols: CodeSymbol[]
  imports: ImportFact[]
  exports: { name: string; local_name: string | null; module: string | null; line: number }[]
  routes: Route[]
}

export interface TreeNode {
  file_id: string | null
  parse_status: 'parsed' | 'partial' | 'failed' | null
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

const DEPENDENTS_LIMIT = 100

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
  symbols: (id: string, q: string) =>
    request<{ total: number; items: SymbolHit[] }>(
      `/analyses/${id}/symbols?limit=30&q=${encodeURIComponent(q)}`,
    ),
  routes: (id: string) =>
    request<{ total: number; items: RouteHit[] }>(`/analyses/${id}/routes`),
  file: (id: string) => request<FileDetail>(`/files/${id}`),
  symbol: (id: string) => request<SymbolDetail>(`/symbols/${id}`),
  dependents: (id: string) =>
    request<{ incoming: RelationshipGroup[] }>(
      `/nodes/${id}/relationships?direction=incoming&limit=${DEPENDENTS_LIMIT}`,
    ),
  tree: (id: string, path: string) =>
    request<{ children: TreeNode[] }>(`/analyses/${id}/tree?path=${encodeURIComponent(path)}`),
}

export const isActive = (run: Analysis | null | undefined) =>
  run?.status === 'queued' || run?.status === 'scanning'
