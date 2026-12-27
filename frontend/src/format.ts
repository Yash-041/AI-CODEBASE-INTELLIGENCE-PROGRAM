import type { AiSource, CodeSymbol, Layer, MapNode, Route } from './api'
import type { Line } from './Rich'

export const count = (n: number) => n.toLocaleString('en')
export const plural = (n: number, word: string) => `${count(n)} ${word}${n === 1 ? '' : 's'}`

export const when = (date: string) =>
  new Date(date).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })

export function bytes(n: number): string {
  if (n < 1000) return `${n} B`
  if (n < 1_000_000) return `${(n / 1000).toFixed(1)} KB`
  return `${(n / 1_000_000).toFixed(1)} MB`
}

export const STAGES = {
  listing: 'Listing files',
  downloading: 'Downloading the commit',
  reading: 'Reading files',
  linking: 'Linking calls and imports',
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

export const LAYERS: Record<Layer, string> = {
  frontend: 'Frontend',
  backend: 'Backend',
  data: 'Data',
  infrastructure: 'Infrastructure',
  tests: 'Tests',
  other: 'Unclassified',
}

export const edgeId = (e: { source: string; target: string }) => `${e.source} > ${e.target}`

export const kindText = (node: MapNode) =>
  ({
    group: 'folder of applications', outside: 'outside the applications', app: 'application', layer: 'layer', folder: 'folder',
    file: 'file', rest: 'less connected', database: 'database', queue: 'queue', service: 'service',
  })[node.kind]

const LAYER_PURPOSE: Record<Layer, string> = {
  frontend: 'What people see and use', backend: 'Answers requests', data: 'Shapes and stores data',
  infrastructure: 'Builds and runs it', tests: 'Checks that it works', other: '',
}
// Names that mean the same in most projects. Any other folder is left without a line.
const FOLDER_PURPOSE: Record<string, string> = {
  components: 'Pieces of the screen', ui: 'Basic screen elements', pages: 'One file per screen', views: 'One file per screen', screens: 'One file per screen',
  layouts: 'Frames around the pages', hooks: 'Shared screen logic', routes: 'Addresses and handlers', routers: 'API endpoints', api: 'API endpoints or calls',
  controllers: 'Handle each request', middleware: 'Runs around each request', services: 'The main logic', models: 'Shape of the stored data',
  schemas: 'Shape of data in and out', migrations: 'Changes to the database', alembic: 'Changes to the database', utils: 'Shared helpers', helpers: 'Shared helpers',
  lib: 'Shared code', core: 'Shared base and settings', config: 'Settings', store: 'State or stored data', types: 'Shared types', tests: 'Checks that it works',
  scripts: 'Tools run by hand', workers: 'Background work', tasks: 'Background work', assets: 'Images and styles', styles: 'Looks', auth: 'Sign-in and access',
}
/** One line on what a box is for, as far as its layer or a common name tells. */
export const purposeOf = (node: MapNode): string =>
  node.kind === 'layer' ? (LAYER_PURPOSE[node.layer as Layer] ?? '')
  : node.kind === 'folder' ? (FOLDER_PURPOSE[node.label.split('/').at(-1)!.toLowerCase()] ?? '')
  : node.kind === 'database' ? 'Keeps the data'
  : node.kind === 'queue' ? 'Holds work for later'
  : /^(Email server|Resend|SendGrid|Mailgun|Postmark)$/.test(node.label) ? 'Sends mail'
  : /^(Groq|OpenAI|Anthropic|Google Gemini|Gemini|Mistral|Cohere|Ollama)$/.test(node.label) ? 'Runs the AI model'
  : ''

export const isOutside = (node: MapNode) => ['database', 'queue', 'service'].includes(node.kind)

export const boxClass = (node: MapNode, small: boolean) =>
  [
    'box', node.open ? 'open' : '', small ? 'small' : '',
    isOutside(node) ? `kind-${node.kind}` : `layer-${node.layer ?? 'mixed'}`,
  ].filter(Boolean).join(' ')

// In the order in which a link with several types takes its look.
export const LINK_TYPES: Record<string, string> = {
  REQUESTS: 'requests',
  CONNECTS: 'connects to',
  CALLS: 'calls',
  RENDERS: 'renders',
  INHERITS: 'extends',
  ROUTES_TO: 'routes to',
  USES: 'uses',
  IMPORTS: 'imports',
}
const mainType = (types: Record<string, number>) =>
  Object.keys(LINK_TYPES).find((type) => type in types) ?? 'IMPORTS'

// Links between parts of the system are named on the map; those within the code are plain lines.
export const linkLook = (types: Record<string, number>) => {
  const type = mainType(types)
  return type === 'REQUESTS' || type === 'CONNECTS' || type === 'IMPORTS' ? type : 'code'
}
export const linkLabel = (types: Record<string, number>) =>
  ({ REQUESTS: 'HTTP', CONNECTS: 'connects', IMPORTS: '', code: '' })[linkLook(types)]

export const linkText = (types: Record<string, number>) =>
  Object.keys(LINK_TYPES)
    .filter((type) => type in types)
    .map((type) => `${LINK_TYPES[type]} ${count(types[type])}×`)
    .join(', ')

const SIGNALS: Record<string, string> = {
  test_path: 'named or placed like a test',
  infrastructure_file: 'a deployment or build file',
  migration_file: 'in a migrations folder',
  sql_file: 'an SQL file',
  declares_routes: 'declares API routes:',
  defines_model: 'defines a stored model:',
  defines_component: 'defines a component:',
  ui_language: 'written in',
  imports_package: 'imports',
  application_uses: 'no signal of its own; the application lists',
  lists_package: 'listed as a dependency:',
  compose_image: 'runs as a container:',
}
export const signalText = (rule: string, detail: string) =>
  `${SIGNALS[rule] ?? rule} ${detail}`.trim()

// How direct the evidence for a link is. Exact links need no remark.
export const certainty = (confidence: number) =>
  confidence >= 0.9 ? '' : confidence >= 0.75 ? 'likely' : 'possible'

export const kindLabel = (symbol: CodeSymbol) =>
  symbol.details.component ? 'component' : symbol.kind

/** What a link says when read as a sentence: "login calls authenticate". */
export const VERBS: Record<string, string> = {
  CALLS: 'calls', RENDERS: 'renders', USES: 'uses', INHERITS: 'extends', ROUTES_TO: 'is handled by',
  REQUESTS: 'sends a request to', IMPORTS: 'imports',
}

export const fileName = (path: string) => path.slice(path.lastIndexOf('/') + 1)

/** "a, b and 3 more" */
export function listing(names: string[], most = 4): string {
  const shown = names.slice(0, names.length === most + 1 ? most + 1 : most)
  if (names.length > shown.length) return `${shown.join(', ')} and ${count(names.length - shown.length)} more`
  return shown.length > 1 ? `${shown.slice(0, -1).join(', ')} and ${shown.at(-1)}` : (shown[0] ?? '')
}

/** Text with `names of code` in it. */
export const pieces = (text: string): Line =>
  text.split('`').map((part, i) => (i % 2 ? { code: part } : part)).filter((part) => part !== '')

export const sourceLink = (s: AiSource) => (s.start ? lineLink(s.file_id!, s.start, s.end ?? s.start) : `/files/${s.file_id}`)
export const placeText = (s: AiSource) =>
  (s.start ? `:${s.start}${s.end && s.end !== s.start ? `–${s.end}` : ''}` : '')
