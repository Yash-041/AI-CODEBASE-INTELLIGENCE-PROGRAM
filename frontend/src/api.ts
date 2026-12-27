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

export type Layer = 'frontend' | 'backend' | 'data' | 'infrastructure' | 'tests' | 'other'

export interface MapNode {
  id: string
  parent: string | null
  kind: 'group' | 'app' | 'outside' | 'layer' | 'folder' | 'file' | 'rest' | 'database' | 'queue' | 'service'
  label: string
  path: string
  layer: Layer | null
  files: number
  lines: number
  symbols: number
  routes: number
  confidence: number | null
  can_open: boolean
  open: boolean
}

export interface MapEdge {
  source: string // depends on target
  target: string
  types: Record<string, number>
  confidence: Record<string, number>
}

export interface Architecture {
  nodes: MapNode[] // parents before children
  edges: MapEdge[]
  layers: Partial<Record<Layer, number>>
  files_on_map: number
  files_scanned: number
  focus: string | null
}

export interface MapDetails {
  id: string
  languages: Record<string, number>
  unclassified: number
  signals: {
    layer: Layer | null
    rule: string
    files: number
    file_id: string
    path: string
    line: number | null
    detail: string
  }[]
  key_files: { file_id: string; path: string; symbols: number; links: number }[]
  manifests: { file_id: string; path: string }[]
}

export interface Evidence {
  total: number
  items: {
    type: string
    rule: string
    confidence: number
    file_id: string
    path: string
    line: number
    source: string
    target: string
    target_file_id: string | null
    target_line: number | null
  }[]
}

export interface SearchHit {
  id: string // of the file, definition or route itself
  layer: Layer
  name: string
  kind: string
  file_id: string
  line: number | null
  path: string
}

export interface ImpactNode extends GraphNode {
  distance: number // links between it and the change
  certain: boolean
  confidence: number // of the weakest link on the way
  through: string // the next node toward the change
  type: string
  line: number
  test: boolean
}

export interface Impact {
  node: GraphNode
  nodes: ImpactNode[] // nearest first
  truncated: boolean
  unlinked_total: number
  unlinked: { file_id: string; path: string; line: number; callee: string }[]
}

export interface Package {
  name: string
  files: number
  framework: string | null
}

export interface Activity {
  languages: { name: string; files: number }[]
  symbols: number
  routes: number
  links: number
  recent: { path: string; language: string | null; lines: number | null; symbols: number }[]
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

function query(values: Record<string, string | string[] | null | undefined>): string {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(values))
    for (const item of [value].flat()) if (item != null) params.append(key, item)
  return params.size ? `?${params}` : ''
}

const DEPENDENTS_LIMIT = 100
const IMPACT_LIMIT = 400
export const PACKAGES_LIMIT = 200

export interface AiStatus { enabled: boolean; model: string; host: string }
export interface AiSource { title: string; path: string | null; file_id: string | null; start: number | null; end: number | null }
export interface AiClaim { text: string; general: boolean; sources: AiSource[] }
export interface AiAnswer {
  found: boolean
  sections: { title: string | null; claims: AiClaim[] }[]
  dropped: number
  caveats: string[]
  next_questions: string[]
  evidence: number
  model: string | null
  cached: boolean
}
export type Place = 'page' | 'server' | 'database' | 'ai' | 'queue' | 'mail' | 'file' | 'cloud'
export interface WalkStep {
  title: string
  call: string | null
  receives: string
  returns: string
  text: string
  place: Place
  name: string
  kind: string
  layer: Layer | null
  path: string
  file_id: string
  start: number
  end: number
  sources: AiSource[]
  link: { step: number; verb: string; back: boolean; certain: boolean } | null
}
export interface Walkthrough {
  found: boolean
  title: string
  summary: string
  steps: WalkStep[]
  dropped: number
  caveats: string[]
  next_questions: string[]
  model: string | null
}
export type AiAbout = 'code' | 'impact'

/** The parts of the whole system, from the scan, and what the AI wrote about them. */
export interface SystemPart {
  key: string; model: Place; name: string; path: string; files: number
  modules: { name: string; files: number; top: { file_id: string; path: string }[] }[]
  packages: string[]
  used_in: { file_id: string; path: string }[]
}
export interface SystemView {
  parts: SystemPart[]
  links: { source: string; target: string; verb: string; certain: boolean }[]
  first: { file_id: string; path: string; uses: number; used_by: number }[]
  story: {
    purpose: string
    parts: { part: string; role: string; text: string; files: { file_id: string; path: string }[] }[]
    links: { source: string; target: string; text: string }[]
    features: { title: string; text: string; question: string }[]
    caveats: string[]
    dropped: number
    model: string
  } | null
}

export interface NamedBox { id: string; label: string }

export const api = {
  ai: () => request<AiStatus>('/ai'),
  explanation: (id: string, about: AiAbout) => request<AiAnswer | false>(`/nodes/${id}/explanation?about=${about}`),
  explain: (id: string, about: AiAbout) => request<AiAnswer>(`/nodes/${id}/explanation?about=${about}`, 'POST'),
  walkthrough: (runId: string, question: string) =>
    request<Walkthrough>(`/analyses/${runId}/walkthrough`, 'POST', { question }),
  system: (runId: string) => request<SystemView>(`/analyses/${runId}/system`),
  explainSystem: (runId: string) => request<SystemView>(`/analyses/${runId}/system`, 'POST'),
  flowQuestion: (runId: string, body: {
    question: string; at: number; steps: { file_id: string; start: number; end: number }[]; history: { question: string; answer: string }[]
  }) => request<AiAnswer>(`/analyses/${runId}/walkthrough/questions`, 'POST', body),
  mapQuestion: (runId: string, body: {
    question: string; open: string[] | null; focus: string | null; picked: string[]; history: { question: string; answer: string }[]
  }) => request<AiAnswer & { boxes: NamedBox[] }>(`/analyses/${runId}/architecture/questions`, 'POST', body),
  question: (runId: string, body: { question: string; file_id: string | null; history: { question: string; answer: string }[] }) =>
    request<AiAnswer>(`/analyses/${runId}/questions`, 'POST', body),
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
  symbols: (id: string, q: string, limit = 30) =>
    request<{ total: number; items: SymbolHit[] }>(
      `/analyses/${id}/symbols?limit=${limit}&q=${encodeURIComponent(q)}`,
    ),
  routes: (id: string) =>
    request<{ total: number; items: RouteHit[] }>(`/analyses/${id}/routes`),
  file: (id: string) => request<FileDetail>(`/files/${id}`),
  symbol: (id: string) => request<SymbolDetail>(`/symbols/${id}`),
  dependents: (id: string) =>
    request<{ node: GraphNode; incoming: RelationshipGroup[] }>(
      `/nodes/${id}/relationships?direction=incoming&limit=${DEPENDENTS_LIMIT}`,
    ),
  outgoing: (id: string) =>
    request<{ node: GraphNode; outgoing: RelationshipGroup[] }>(
      `/nodes/${id}/relationships?direction=outgoing&limit=${DEPENDENTS_LIMIT}`,
    ),
  impact: (id: string, depth: number) =>
    request<Impact>(`/nodes/${id}/impact?depth=${depth}&limit=${IMPACT_LIMIT}`),
  packages: (id: string) =>
    request<Package[]>(`/analyses/${id}/packages?limit=${PACKAGES_LIMIT}`),
  activity: (id: string) => request<Activity>(`/analyses/${id}/activity`),
  // Without `open`, the server chooses what to show first.
  architecture: (id: string, open: string[] | null, focus: string | null) =>
    request<Architecture>(
      `/analyses/${id}/architecture${query({ open: open?.length === 0 ? [''] : open, focus })}`,
    ),
  mapDetails: (id: string, box: string, focus: string | null) =>
    request<MapDetails>(`/analyses/${id}/architecture/details${query({ id: box, focus })}`),
  mapEvidence: (id: string, source: string, target: string, focus: string | null) =>
    request<Evidence>(`/analyses/${id}/architecture/evidence${query({ source, target, focus })}`),
  mapSearch: (id: string, q: string) =>
    request<SearchHit[]>(`/analyses/${id}/architecture/search${query({ q })}`),
  tree: (id: string, path: string) =>
    request<{ children: TreeNode[] }>(`/analyses/${id}/tree?path=${encodeURIComponent(path)}`),
}

export const isActive = (run: Analysis | null | undefined) =>
  run?.status === 'queued' || run?.status === 'scanning'
