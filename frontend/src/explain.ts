import type { CodeSymbol, FileDetail, GraphNode, RelationshipGroup, Route, SymbolDetail } from './api'
import { count, fileName, kindLabel, lineLink, plural, routePath } from './format'
import type { Line, Piece } from './Rich'

// Plain sentences made from what the scan recorded. Nothing here is generated or guessed.

export const nodePiece = (n: GraphNode): Piece => ({
  code: n.kind === 'file' ? fileName(n.name) : n.name,
  to: n.file_id ? (n.start_line && n.kind !== 'file' ? lineLink(n.file_id, n.start_line, n.end_line ?? undefined) : `/files/${n.file_id}`) : undefined,
})
const symbolPiece = (s: CodeSymbol): Piece => ({ code: s.name, to: lineLink(s.file_id, s.start_line, s.end_line) })

/** "a, b and 3 more", with links */
export function series(pieces: Piece[], most = 5): Line {
  const shown = pieces.slice(0, pieces.length === most + 1 ? most + 1 : most)
  const rest = pieces.length - shown.length
  return shown.flatMap((piece, i) => [
    ...(i === 0 ? [] : [i === shown.length - 1 && !rest ? ' and ' : ', ']), piece,
  ]).concat(rest ? [` and ${count(rest)} more`] : [])
}

const unique = (nodes: GraphNode[]) => [...new Map(nodes.map((n) => [n.id, n])).values()]
const article = (word: string) => (/^[aeiou]/.test(word) ? 'an' : 'a')

export function explainSymbol(s: SymbolDetail, incoming: RelationshipGroup[], routes: Route[]): Line[] {
  const kind = kindLabel(s)
  const isAsync = /^(export\s+)?(default\s+)?async\b/.test(s.signature)
  const lines: Line[] = [[
    { code: s.name }, ` is ${isAsync ? 'an async' : article(kind)} ${kind} of ${plural(s.end_line - s.start_line + 1, 'line')}`,
    ...(s.details.exported ? [', exported for other files'] : []), '.',
    ...(s.docstring ? [` The code describes it as “${s.docstring.replace(/[.\s]+$/, '')}”.`] : []),
  ]]
  if (routes.length)
    lines.push(['It answers ', ...series(routes.map((r) => ({ code: `${r.method} ${routePath(r)}`, to: lineLink(r.file_id, r.line) }))), '.'])

  const inside = unique(s.calls.filter((c) => c.target && c.kind !== 'ref' && c.resolution === 'resolved').map((c) => c.target!))
  const passed = unique(s.calls.filter((c) => c.target && c.kind === 'ref' && c.resolution === 'resolved').map((c) => c.target!))
  const packages = [...new Set(s.calls.filter((c) => c.resolution === 'external').map((c) => c.detail!))].filter((p) => !['builtins', 'globals'].includes(p))
  const lost = s.calls.filter((c) => c.resolution === 'unresolved').length
  if (inside.length) lines.push(['It calls ', ...series(inside.map(nodePiece)), '.'])
  if (passed.length) lines.push(['It passes on ', ...series(passed.map(nodePiece)), ' for something else to call.'])
  if (packages.length) lines.push(['From outside the repository it uses ', ...series(packages.map((code) => ({ code }))), '.'])
  if (lost) lines.push([`${plural(lost, 'call')} inside it could not be followed from the source alone.`])

  const users = incoming.filter((g) => ['CALLS', 'RENDERS', 'USES', 'INHERITS', 'REQUESTS'].includes(g.type))
  const nodes = unique(users.flatMap((g) => g.items.map((i) => i.node)))
  if (nodes.length) lines.push(['It is used by ', ...series(nodes.map(nodePiece)), '.'])
  else if (!routes.length) lines.push(['The scan found nothing else in the repository that uses it.'])
  return lines
}

export function explainFile(file: FileDetail, incoming: RelationshipGroup[]): Line[] {
  const tops = file.symbols.filter((s) => !s.parent_id)
  const inside = file.imports.filter((i) => i.resolution === 'resolved')
  const outside = [...new Set(file.imports.filter((i) => i.resolution === 'external').map((i) => i.detail === 'standard_library' ? '' : i.module.split(/[./](?!.*@)/)[0]))].filter(Boolean)
  const lines: Line[] = [[
    { code: fileName(file.path) }, ` is ${file.language ? `${article(file.language.toLowerCase())} ${file.language}` : 'a'} file of ${plural(file.line_count ?? 0, 'line')}.`,
  ]]
  if (tops.length) lines.push([`It defines `, ...series(tops.map(symbolPiece), 8), '.'])
  if (file.routes.length)
    lines.push(['It declares ', ...series(file.routes.map((r) => ({ code: `${r.method} ${routePath(r)}`, to: lineLink(file.id, r.line) }))), '.'])
  const users = incoming.find((g) => g.type === 'IMPORTS')
  if (users) lines.push(['It is imported by ', ...series(users.items.map((i) => nodePiece(i.node))), users.total > users.items.length ? ` (${count(users.total)} in all).` : '.'])
  if (inside.length || outside.length)
    lines.push([
      'It imports ',
      ...(inside.length ? [`${plural(new Set(inside.map((i) => i.target_id)).size, 'file')} of this repository`] : []),
      ...(inside.length && outside.length ? [' and '] : []),
      ...(outside.length ? ['the packages ', ...series(outside.map((code) => ({ code })))] : []), '.',
    ])
  return lines
}
