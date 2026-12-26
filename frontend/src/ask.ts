import type { QueryClient } from '@tanstack/react-query'
import { api, type Analysis, type GraphNode, type SearchHit, type SymbolDetail } from './api'
import { explainFile, explainSymbol, nodePiece, series } from './explain'
import { count, fileName, LAYERS, lineLink, plural, VERBS } from './format'
import { impactSummary, trail } from './impact'
import type { Line, Piece } from './Rich'
import { dependentsQuery, fileQuery, firstMapQuery, impactQuery, outgoingQuery, packagesQuery, symbolQuery } from './workspace'

// Answers questions by looking them up in the scan. There is no AI model behind this: it matches words of
// the question with names in the code and reports what the graph says about them. When a model is
// connected, it can replace `ask` and keep the same blocks.

export type Block =
  | { type: 'text'; line: Line }
  | { type: 'list'; items: Line[] }
  | { type: 'code'; fileId: string; path: string; start: number; lines: string[]; language: string | null }
  | { type: 'link'; text: string; to: string }
export interface Update { doing?: string; block?: Block; follow?: string[] }
export interface Context {
  client: QueryClient
  run: Analysis
  repo: string
  fileId: string | null // the file opened last, for "this file"
  to: (section?: string, query?: string) => string
}

const text = (...line: Line): Update => ({ block: { type: 'text', line } })

const STOP = new Set(
  `a an and any are as at be been by can code codebase could describe do does everything explain file find for from
  function functions gets give happen happens have how i if in into is it its me method module modules my of on or
  other process project please repo repository service show simple some system tell that the their them there these
  this to us use used uses using want was we what when where which who whose why will with word words work works would you
  class classes component change changing break breaks depend depends call calls connection configured defined handled
  implemented located architecture stored done called route routes endpoint endpoints api logic flow`.split(/\s+/),
)
// Words that people ask with, and the words that code uses for the same thing.
const TOPICS: string[][] = [
  ['auth', 'login', 'token', 'password', 'session', 'signin', 'credential', 'jwt', 'permission'],
  ['database', 'db', 'engine', 'session', 'migration', 'model', 'sql', 'pool'],
  ['config', 'settings', 'env', 'options'],
  ['payment', 'checkout', 'billing', 'stripe', 'invoice'],
  ['email', 'mail', 'smtp', 'notification'],
  ['upload', 'storage', 'file', 'attachment'],
  ['queue', 'worker', 'job', 'task', 'schedule'],
  ['error', 'exception', 'handler', 'failure'],
  ['test', 'fixture', 'mock'],
  ['search', 'query', 'filter', 'index'],
]
const ALIASES: Record<string, string> = {
  authentication: 'auth', authorization: 'auth', authenticate: 'auth', signin: 'login', logging: 'login', databases: 'database',
  configuration: 'config', configure: 'config', settings: 'config', payments: 'payment', emails: 'email', errors: 'error',
}

const words = (q: string) =>
  [...new Set(q.toLowerCase().replace(/[^\w./\s-]/g, ' ').split(/\s+/).map((w) => w.replace(/^[.-]+|[.-]+$/g, '')))]
    .filter((w) => w.length > 1 && !STOP.has(w))

/** Names written as in code: `quoted`, snake_case, camelCase, dotted or with a path. */
const names = (q: string) => [
  ...[...q.matchAll(/`([^`]+)`/g)].map((m) => m[1].replace(/\(.*\)$/, '')),
  ...q.split(/[\s,?!"'“”]+/).map((w) => w.replace(/^[`(]+|[`).:;]+$/g, '').replace(/\(.*$/, ''))
    .filter((w) => /^[@\w./-]+$/.test(w) && (/[a-z][A-Z]/.test(w) || /\w[_/]\w/.test(w) || /\w\.\w/.test(w))),
]

async function target(q: string, { client, run, fileId }: Context): Promise<SearchHit | GraphNode | null> {
  if (/\b(this|the current) (file|module|code)\b/i.test(q) && fileId) {
    const file = await client.fetchQuery(fileQuery(fileId)).catch(() => null)
    if (file) return { id: file.id, kind: 'file', name: file.path, file_id: file.id, path: file.path, start_line: null, end_line: null }
  }
  for (const name of [...names(q), ...words(q)]) {
    const hits = await api.mapSearch(run.id, name)
    const last = name.split('/').at(-1)!.toLowerCase()
    const exact = hits.find((h) => [h.name.toLowerCase(), h.path.toLowerCase()].includes(name.toLowerCase()) || h.name.toLowerCase() === last)
      ?? hits.find((h) => h.name.toLowerCase().replace(/\.\w+$/, '') === last)
    if (exact) return exact
  }
  return null
}

const placeOf = (h: SearchHit | GraphNode): GraphNode =>
  'start_line' in h ? h : { id: h.id, kind: h.kind, name: h.name, file_id: h.file_id, path: h.path, start_line: h.line, end_line: null }

export async function* ask(question: string, context: Context): AsyncGenerator<Update> {
  const q = question.trim()
  const change = /\bwhat (happens|breaks|will happen)\b|\bimpact\b|\b(i|we) (change|edit|rename|remove|delete)\b/i.test(q)
  const depends = /\bdepends? (up)?on\b|\brel(y|ies) on\b|\bwho (calls|uses)\b|\bwhat (calls|uses)\b|\bcallers? of\b|\bused by\b|\bcalled\b.*\bfrom\b/i.test(q)
  const describe = /\b(explain|describe|what (does|is)|summari[sz]e|tell me about)\b/i.test(q)
  const topical = words(q)

  if (change || depends) {
    yield { doing: 'Finding the code you mean' }
    const found = await target(q, context)
    if (!found) {
      yield text('I need the name of a file, function, class or route for that. Nothing in the scan is called exactly what you wrote.')
      yield { follow: await suggestions(context) }
      return
    }
    yield* impact(placeOf(found), context)
    return
  }
  if (describe && (names(q).length || /\b(this|the current) (file|module|code)\b/i.test(q))) {
    yield { doing: 'Finding the code you mean' }
    const found = await target(q, context)
    if (found) {
      yield* explain(placeOf(found), context)
      return
    }
    if (/\bthis (file|module|code)\b/i.test(q)) {
      yield text('Open the file in the code explorer first, then ask again. Or write its name.')
      yield { follow: await suggestions(context) }
      return
    }
  }
  if (!topical.length || (/\b(overview|structure|architecture)\b/i.test(q) && !topical.some((w) => topicOf(w)))) {
    yield* overview(context)
    return
  }
  yield* topic(q, topical, context)
}

const topicOf = (word: string) => TOPICS.find((t) => t.includes(ALIASES[word] ?? word))

async function* overview({ client, run, repo, to }: Context): AsyncGenerator<Update> {
  yield { doing: 'Reading the architecture' }
  const [map, packages] = await Promise.all([client.fetchQuery(firstMapQuery(run.id)), client.fetchQuery(packagesQuery(run.id))])
  const summary = run.summary!
  const languages = [...summary.languages].sort((a, b) => b.lines - a.lines).slice(0, 3).map((l) => l.name)
  const frameworks = packages.filter((p) => p.framework).slice(0, 6).map((p): Piece => ({ code: p.framework! }))
  yield text(
    { code: repo }, ` has ${plural(summary.files_discovered, 'file')}, mostly ${languages.join(', ')}`,
    ...(frameworks.length ? [', built with ', ...series(frameworks, 6)] : []), '.',
  )
  const apps = map.nodes.filter((n) => n.kind === 'app')
  const outside = map.nodes.filter((n) => ['database', 'queue', 'service'].includes(n.kind))
  if (apps.length) yield text(`The scan found ${plural(apps.length, 'application')}: `, ...series(apps.map((a) => ({ code: a.label }))), '.')
  const layers = Object.entries(map.layers).filter(([l]) => l !== 'other').sort((a, b) => b[1] - a[1])
  if (layers.length)
    yield { block: { type: 'list', items: layers.map(([layer, files]) => [`${LAYERS[layer as keyof typeof LAYERS]}: ${plural(files, 'file')}`]) } }
  const label = new Map(map.nodes.map((n) => [n.id, n.label]))
  const requests = map.edges.filter((e) => 'REQUESTS' in e.types).length
  if (requests || outside.length)
    yield text(
      ...(requests ? ['The frontend talks to the backend over HTTP. '] : []),
      ...(outside.length ? ['Outside systems it connects to: ', ...series(outside.map((o) => ({ code: label.get(o.id)! }))), '.'] : []),
    )
  yield { block: { type: 'link', text: 'Open the architecture map', to: to('architecture') } }
  yield { follow: await suggestions({ client, run, repo, to, fileId: null }) }
}

async function* explain(node: GraphNode, context: Context): AsyncGenerator<Update> {
  const { client, to } = context
  yield { doing: `Reading ${node.kind === 'file' ? fileName(node.name) : node.name}` }
  const before = await client.fetchQuery(dependentsQuery(node.id))
  if (node.kind === 'file') {
    const file = await client.fetchQuery(fileQuery(node.id))
    for (const line of explainFile(file, before.incoming)) yield text(...line)
    const tops = file.symbols.filter((s) => !s.parent_id && s.docstring).slice(0, 5)
    if (tops.length)
      yield { block: { type: 'list', items: tops.map((s) => [{ code: s.name, to: lineLink(file.id, s.start_line, s.end_line) }, `: ${s.docstring}`]) } }
    yield { block: { type: 'link', text: 'Read the file', to: `/files/${file.id}` } }
    yield { follow: [`What happens if I change ${fileName(file.path)}?`, ...file.symbols.filter((s) => !s.parent_id).slice(0, 2).map((s) => `Explain \`${s.name}\``)] }
    return
  }
  if (node.kind === 'route') {
    yield* route(node, context)
    return
  }
  const detail = await client.fetchQuery(symbolQuery(node.id))
  const file = await client.fetchQuery(fileQuery(detail.file_id))
  for (const line of explainSymbol(detail, before.incoming, file.routes.filter((r) => r.handler_id === node.id))) yield text(...line)
  yield snippet(detail, file.content, file.language)
  yield { block: { type: 'link', text: 'Follow its calls', to: to('flows', `start=${node.id}`) } }
  yield { follow: [`What happens if I change \`${node.name}\`?`, `Explain ${fileName(file.path)}`] }
}

const LONGEST = 24
function snippet(s: SymbolDetail, content: string | null, language: string | null): Update {
  if (!content) return {}
  const lines = content.split('\n').slice(s.start_line - 1, Math.min(s.end_line, s.start_line - 1 + LONGEST))
  return { block: { type: 'code', fileId: s.file_id, path: s.path, start: s.start_line, lines, language } }
}

async function* impact(node: GraphNode, { client, to }: Context): AsyncGenerator<Update> {
  yield { doing: `Following everything that depends on ${node.kind === 'file' ? fileName(node.name) : node.name}` }
  const result = await client.fetchQuery(impactQuery(node.id, 5))
  yield text(impactSummary(result, result.nodes).join(' '))
  const direct = result.nodes.filter((n) => n.distance === 1).slice(0, 10)
  if (direct.length)
    yield {
      block: {
        type: 'list',
        items: direct.map((n) => [nodePiece(n), ` ${VERBS[n.type] ?? 'uses'} it in `, { code: `${n.path}:${n.line}`, to: lineLink(n.file_id!, n.line) }, ...(n.test ? [' (test)'] : [])]),
      },
    }
  const far = result.nodes.filter((n) => n.certain && !n.test).at(-1)
  if (far && far.distance > 1)
    yield text(
      'The longest certain way out: ', { code: result.node.name },
      ...trail(result.nodes, far.id).flatMap((n): Line => [' → ', nodePiece(n)]), '.',
    )
  yield { block: { type: 'link', text: 'See it in the impact analyzer', to: to('impact', `at=${node.id}`) } }
  yield { follow: [`Explain \`${node.kind === 'file' ? fileName(node.name) : node.name}\``, ...direct.filter((n) => !n.test && n.kind !== 'route').slice(0, 2).map((n) => `What happens if I change \`${n.kind === 'file' ? fileName(n.name) : n.name}\`?`)] }
}

/** A request, told from the code that sends it to the code that answers. */
async function* route(node: GraphNode, { client, to }: Context): AsyncGenerator<Update> {
  const [before, after] = await Promise.all([client.fetchQuery(impactQuery(node.id, 4)), client.fetchQuery(outgoingQuery(node.id))])
  const handler = after.outgoing.find((g) => g.type === 'ROUTES_TO')?.items[0]?.node
  const senders = before.nodes.filter((n) => n.type === 'REQUESTS')
  const screens = before.nodes.filter((n) => n.distance > 1 && !n.test && n.certain)
  if (senders.length) {
    yield text('In this repository the request is sent by ', ...series(senders.map(nodePiece)), ...(screens.length ? [', which is used by ', ...series(screens.map(nodePiece), 3)] : []), '.')
  }
  if (!handler) {
    yield text(nodePiece(node), ' is declared, but the scan could not tell which function handles it.')
    return
  }
  const detail = await client.fetchQuery(symbolQuery(handler.id))
  const steps = [...new Map(detail.calls.filter((c) => c.target && c.resolution === 'resolved').map((c) => [c.target!.id, c])).values()]
  yield text(nodePiece(node), ' is handled by ', nodePiece(handler), ...(steps.length ? [', which goes through these steps in order:'] : ['.']))
  if (steps.length)
    yield {
      block: {
        type: 'list',
        items: await Promise.all(steps.slice(0, 8).map(async (c): Promise<Line> => {
          const inner = await client.fetchQuery(symbolQuery(c.target!.id)).catch(() => null)
          return [
            ...(c.kind === 'ref' ? ['passes on '] : []), nodePiece(c.target!), ' on ', { code: `line ${c.line}`, to: lineLink(handler.file_id!, c.line) },
            ...(inner?.docstring ? [`: ${inner.docstring}`] : []),
          ]
        })),
      },
    }
  const file = await client.fetchQuery(fileQuery(detail.file_id))
  yield snippet(detail, file.content, file.language)
  yield { block: { type: 'link', text: 'Open this flow', to: to('flows', `start=${node.id}`) } }
}

async function* topic(q: string, asked: string[], context: Context): AsyncGenerator<Update> {
  const { client, run } = context
  const own = asked.map((w) => ALIASES[w] ?? w)
  const related = own.flatMap((w) => topicOf(w) ?? [])
  const terms = [...new Set([...own, ...asked, ...related])].slice(0, 9)
  yield { doing: `Searching the scan for ${terms.slice(0, 4).join(', ')}` }
  const found = await Promise.all(terms.map((t) => api.mapSearch(run.id, t).catch(() => [])))
  // Words from the question count most, and names that start with one more than names that contain it.
  const score = new Map<string, { hit: SearchHit; points: number }>()
  const wantsTests = own.includes('test')
  found.forEach((hits, i) => hits.forEach((hit) => {
    const weight = own.includes(terms[i]) ? 6 : asked.includes(terms[i]) ? 5 : 2
    const bare = fileName(hit.name).toLowerCase()
    let points = weight + (bare.split(/[._\s/-]/).includes(terms[i]) ? 2 : 0) + (hit.kind === 'route' ? 1 : 0)
    if (hit.layer === 'tests' && !wantsTests) points -= 6
    if (/(^|\/)(generated|client|dist|migrations?|alembic)\//.test(hit.path) || /\.gen\./.test(hit.path)) points -= 3
    const old = score.get(hit.id)
    if (old) old.points += points
    else score.set(hit.id, { hit, points })
  }))
  const ranked = [...score.values()].filter((s) => s.points > 1).sort((a, b) => b.points - a.points).map((s) => s.hit)
  if (!ranked.length) {
    yield text(`Nothing in the scan is named after ${terms.slice(0, 3).map((t) => `“${t}”`).join(', ')}. I only find code by its names, so try a word that the code itself would use.`)
    yield { follow: await suggestions(context) }
    return
  }
  const routes = ranked.filter((h) => h.kind === 'route')
  const symbols = ranked.filter((h) => !['route', 'file'].includes(h.kind))
  const files = [...new Map(ranked.map((h) => [h.file_id, h])).values()]
  const layers = [...new Set(files.slice(0, 6).map((h) => LAYERS[h.layer]))]
  yield text(
    `${count(ranked.length)} ${ranked.length === 1 ? 'piece' : 'pieces'} of code match ${terms.slice(0, 3).join(', ')}, in ${layers.slice(0, 3).join(', ').toLowerCase()} code. The closest are in `,
    ...series(files.slice(0, 3).map((h) => ({ code: h.path, to: `/files/${h.file_id}` }))), '.',
  )
  const how = /\bhow\b|process|flow|architecture/i.test(q)
  if (how && routes.length) {
    yield { doing: `Following ${routes[0].name}` }
    yield* route(placeOf(routes[0]), context)
  }
  const details = (await Promise.all(symbols.slice(0, 6).map((h) => client.fetchQuery(symbolQuery(h.id)).catch(() => null)))).filter((d) => !!d)
  if (details.length) {
    yield text(how && routes.length ? 'Other code that belongs to it:' : 'What it consists of:')
    yield {
      block: {
        type: 'list',
        items: details.map((d) => [
          { code: d.qualified_name, to: lineLink(d.file_id, d.start_line, d.end_line) }, ` in ${d.path}`, ...(d.docstring ? [`: ${d.docstring}`] : []),
        ]),
      },
    }
    if (!(how && routes.length)) {
      const file = await client.fetchQuery(fileQuery(details[0].file_id))
      yield snippet(details[0], file.content, file.language)
    }
  } else if (files.length) {
    const file = await client.fetchQuery(fileQuery(files[0].file_id))
    for (const line of explainFile(file, (await client.fetchQuery(dependentsQuery(file.id))).incoming)) yield text(...line)
  }
  const top = details[0]
  yield {
    follow: [
      ...(top ? [`What happens if I change \`${top.name}\`?`, `Explain \`${top.name}\``] : []),
      `Explain ${fileName(files[0].path)}`,
    ],
  }
}

/** Questions that the scan can answer about this repository. */
export async function suggestions({ client, run }: Pick<Context, 'client' | 'run'> & Partial<Context>): Promise<string[]> {
  const map = await client.fetchQuery(firstMapQuery(run.id))
  const top = map.nodes.filter((n) => n.parent === null && n.files > 0).sort((a, b) => b.files - a.files)[0]
  if (!top) return ['Give me an overview of this repository']
  const { key_files: files } = await client.fetchQuery({
    queryKey: ['map-details', run.id, top.id, null], queryFn: () => api.mapDetails(run.id, top.id, null), staleTime: Infinity,
  })
  return [
    'Give me an overview of this repository',
    ...(files[0] ? [`What happens if I change ${files[0].path}?`] : []),
    ...(files[1] ? [`Explain ${files[1].path} in simple words`] : []),
  ]
}
