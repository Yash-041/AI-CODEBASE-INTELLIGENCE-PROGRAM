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

export const routePath = (route: Route) =>
  route.path === null ? `${route.prefix} (path is not a literal)` : route.prefix + route.path || '/'

export const kindLabel = (symbol: CodeSymbol) =>
  symbol.details.component ? 'component' : symbol.kind
