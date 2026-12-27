import {
  Box, Braces, CircleHelp, Component, Ellipsis, FileCode, FunctionSquare, Globe, ListOrdered, Package, Type, type LucideIcon,
} from 'lucide-react'
import { Fragment } from 'react'
import type { Analysis, MapNode } from './api'
import { count, isOutside, kindText, plural, purposeOf } from './format'

const PATHS = {
  frontend: 'M2 3.5h12v9H2zM2 6.5h12M4 5h.01M6 5h.01',
  backend: 'M6 4 2.5 8 6 12M10 4l3.5 4L10 12',
  database: 'M3 4c0-2.7 10-2.7 10 0v8c0 2.7-10 2.7-10 0zM3 4c0 2.7 10 2.7 10 0M3 8c0 2.7 10 2.7 10 0',
  infrastructure: 'M4.5 12.5a3 3 0 0 1-.2-6 4 4 0 0 1 7.6.8 2.6 2.6 0 0 1-.4 5.2z',
  tests: 'M6 2h4M6.5 2v4L3 13.5h10L9.5 6V2M5 10h6',
  queue: 'M2.5 4h11M2.5 8h11M2.5 12h11',
  service: 'M7 3H3v10h10V9M9.5 2.5h4v4M13.5 2.5 7.5 8.5',
  folder: 'M2 4h4l1.5 2H14v7H2z',
  file: 'M4 2h5l3 3v9H4zM9 2v3h3',
  app: 'M8 1.8 13.5 5v6L8 14.2 2.5 11V5zM2.5 5 8 8.2 13.5 5M8 8.2v6',
}

function pathOf({ kind, layer }: MapNode): string {
  if (kind === 'database' || kind === 'queue' || kind === 'service') return PATHS[kind]
  if (kind === 'layer') {
    if (layer === 'data') return PATHS.database
    return layer && layer !== 'other' ? PATHS[layer] : PATHS.folder
  }
  return kind === 'file' || kind === 'app' ? PATHS[kind] : PATHS.folder
}

const BoxIcon = ({ node }: { node: MapNode }) => (
  <svg
    className="box-icon" viewBox="0 0 16 16" aria-hidden="true"
    fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round"
  >
    <path d={pathOf(node)} />
  </svg>
)

/** What a box on the map says. */
export function BoxFace({ node, small }: { node: MapNode; small: boolean }) {
  const words = small || node.open ? [node.label] : node.label.split(/(?<=[/_.-])/)
  return (
    <>
      <BoxIcon node={node} />
      <div className="box-text">
        <strong>{words.map((part, i) => <Fragment key={i}>{part}<wbr /></Fragment>)}</strong>
        {!small && purposeOf(node) && <span className="purpose-line">{purposeOf(node)}</span>}
        {small && node.kind === 'file' ? null : (
          <span className={small ? 'count' : ''}>
            {node.kind === 'file' || isOutside(node)
              ? kindText(node)
              : small ? count(node.files) : plural(node.files, 'file')}
          </span>
        )}
      </div>
    </>
  )
}

const STATUS = {
  queued: { text: 'Waiting', path: 'M8 4.5V8l2.5 1.5' },
  scanning: { text: 'Scanning', path: '' },
  completed: { text: 'Scanned', path: 'M5 8.2 7.2 10.4 11 6' },
  failed: { text: 'Failed', path: 'M8 4.5v4M8 11.2h.01' },
  cancelled: { text: 'Cancelled', path: 'M5 8h6' },
}

/** The state of a scan: a word, with a shape so that it does not depend on colour. */
export function Status({ run }: { run: Analysis | null }) {
  if (!run) return <span className="status">Not scanned yet</span>
  const { text, path } = STATUS[run.status]
  return (
    <span className={`status ${run.status}`}>
      <svg
        viewBox="0 0 16 16" aria-hidden="true"
        fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"
      >
        {run.status === 'scanning'
          ? <path className="spin" d="M8 1.8A6.2 6.2 0 1 1 1.8 8" />
          : <circle cx="8" cy="8" r="6.2" />}
        <path d={path} />
      </svg>
      {text}
    </span>
  )
}

const KINDS: Record<string, LucideIcon> = {
  file: FileCode, route: Globe, external: Package, class: Box, component: Component, interface: Braces,
  lost: CircleHelp, more: Ellipsis,
  type: Type, enum: ListOrdered, namespace: Braces,
}

/** What a piece of code is: a file, a function, a route and so on. */
export function KindIcon({ kind }: { kind: string }) {
  const Icon = KINDS[kind] ?? FunctionSquare
  return <Icon className={`kind-icon is-${kind}`} aria-hidden="true" />
}

export const Mark = () => (
  <svg className="mark" viewBox="0 0 24 24" aria-hidden="true">
    <rect width="24" height="24" rx="6" />
    <path d="M7 12h4.5M11.5 12 17 7M11.5 12 17 17" />
    <circle cx="6.8" cy="12" r="2.3" />
    <circle cx="17.2" cy="6.8" r="1.9" />
    <circle cx="17.2" cy="17.2" r="1.9" />
  </svg>
)
