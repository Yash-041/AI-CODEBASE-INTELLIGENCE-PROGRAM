import type { CodeSymbol, Route } from './api'

export const count = (n: number) => n.toLocaleString('en')

export function bytes(n: number): string {
  if (n < 1000) return `${n} B`
  if (n < 1_000_000) return `${(n / 1000).toFixed(1)} KB`
  return `${(n / 1_000_000).toFixed(1)} MB`
}

const REASONS: Record<string, string> = {
  ignored_directory: 'ignored folder',
  sensitive: 'may contain secrets',
  generated: 'generated',
  binary: 'binary',
  too_large: 'too large',
  symlink: 'symbolic link',
  submodule: 'submodule',
  lfs_pointer: 'stored in Git LFS',
  not_in_archive: 'missing from archive',
}
export const reason = (key: string | null) => (key ? (REASONS[key] ?? key) : '')

export const lineLink = (fileId: string, start: number, end = start) =>
  `/files/${fileId}#L${start}${end > start ? `-${end}` : ''}`

export function routePath(route: Route): string {
  if (route.path === null) return `${route.prefix} (path is not a literal)`
  // Scans made before the graph have only the path as declared.
  if (!route.full_paths.length) return route.prefix + route.path || '/'
  return route.full_paths.map((p) => (p.complete ? p.path : `…${p.path}`)).join(', ')
}

const UNRESOLVED: Record<string, string> = {
  local_variable: 'comes from a local variable',
  unknown_type: 'type of the object is unknown',
  unknown_receiver: 'object is unknown',
  unknown_attribute: 'not found on that object',
  unknown_name: 'name not found',
  module_not_found: 'module not found',
  folder_only: 'a folder without its own file',
  not_a_function: 'not a function or class',
}
export const unresolvedReason = (key: string | null) => (key ? (UNRESOLVED[key] ?? key) : '')

// How direct the evidence for a link is. Exact links need no remark.
export const certainty = (confidence: number) =>
  confidence >= 0.9 ? '' : confidence >= 0.75 ? 'likely' : 'possible'

export const kindLabel = (symbol: CodeSymbol) =>
  symbol.details.component ? 'component' : symbol.kind
