import { useQuery } from '@tanstack/react-query'
import { ChevronRight, CircleAlert } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type TreeNode } from './api'
import { plural, reason } from './format'
import { Failure, Skeleton } from './ui'

/** Loads one folder level at a time, using native disclosure widgets for keyboard support. */
export function FileTree({ runId, path = '', current }: { runId: string; path?: string; current?: string }) {
  const tree = useQuery({
    queryKey: ['tree', runId, path],
    queryFn: () => api.tree(runId, path),
    staleTime: Infinity, // a completed scan never changes
  })
  if (tree.isPending) return <Skeleton rows={path ? 2 : 8} />
  if (tree.error) return <Failure error={tree.error} />
  if (tree.data.children.length === 0) return <p className="muted">This commit has no files.</p>
  return (
    <ul className="tree">
      {tree.data.children.map((node) => (
        <li key={node.path}>
          {node.type === 'directory' && node.status === null ? (
            <Folder runId={runId} node={node} current={current} />
          ) : (
            <Leaf node={node} current={current === node.path} />
          )}
        </li>
      ))}
    </ul>
  )
}

function Folder({ runId, node, current }: { runId: string; node: TreeNode; current?: string }) {
  const holds = !!current?.startsWith(`${node.path}/`)
  const [open, setOpen] = useState(holds)
  // Opening a file from elsewhere opens its folders. They stay open afterwards.
  const [held, setHeld] = useState(holds)
  if (held !== holds) {
    setHeld(holds)
    if (holds) setOpen(true)
  }
  return (
    <details open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary><ChevronRight aria-hidden="true" /><span>{node.name}</span></summary>
      {open && <FileTree runId={runId} path={node.path} current={current} />}
    </details>
  )
}

function Leaf({ node, current }: { node: TreeNode; current: boolean }) {
  const name = node.name + (node.type === 'directory' ? '/' : '')
  if (node.status !== 'included' || !node.file_id) {
    const why = node.status === 'metadata' ? 'lockfile, not read' : `not read: ${reason(node.skip_reason)}`
    return <span className="leaf skipped" title={why}>{name}<span className="sr-only">, {why}</span></span>
  }
  const trouble = { failed: 'could not be parsed', partial: 'partly parsed', parsed: '' }[node.parse_status ?? 'parsed']
  return (
    <Link
      className="leaf" to={`/files/${node.file_id}`} aria-current={current || undefined}
      title={[node.language, node.line_count !== null && plural(node.line_count, 'line'), trouble].filter(Boolean).join(', ')}
    >
      {name}{trouble && <CircleAlert className="warning" aria-label={trouble} />}
    </Link>
  )
}
