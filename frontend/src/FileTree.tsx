import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type TreeNode } from './api'
import { bytes, count, reason } from './format'

/** Loads one folder level at a time, using native disclosure widgets for keyboard support. */
export function FileTree({ runId, path = '' }: { runId: string; path?: string }) {
  const tree = useQuery({
    queryKey: ['tree', runId, path],
    queryFn: () => api.tree(runId, path),
    staleTime: Infinity, // a completed scan never changes
  })
  if (tree.isPending) return <p className="muted">Loading…</p>
  if (tree.error) return <p className="error" role="alert">{tree.error.message}</p>
  if (tree.data.children.length === 0) return <p className="muted">This commit has no files.</p>
  return (
    <ul className="tree">
      {tree.data.children.map((node) => (
        <li key={node.path}>
          {node.type === 'directory' && node.status === null ? (
            <Folder runId={runId} node={node} />
          ) : (
            <Leaf node={node} />
          )}
        </li>
      ))}
    </ul>
  )
}

function Folder({ runId, node }: { runId: string; node: TreeNode }) {
  const [open, setOpen] = useState(false)
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>
        <span className="name">{node.name}/</span>
        <span className="muted">
          {count(node.included_count)} of {count(node.file_count)} read
        </span>
      </summary>
      {open && <FileTree runId={runId} path={node.path} />}
    </details>
  )
}

function Leaf({ node }: { node: TreeNode }) {
  const skipped = node.status === 'skipped'
  const detail = skipped
    ? `skipped: ${reason(node.skip_reason)}`
    : node.status === 'metadata'
      ? 'lockfile, not read'
      : [node.language, node.line_count !== null && `${count(node.line_count)} lines`]
          .concat(node.parse_status === 'failed' ? 'could not be parsed' : [])
          .concat(node.parse_status === 'partial' ? 'partly parsed' : [])
          .filter(Boolean)
          .join(' · ')
  return (
    <div className={`leaf ${skipped ? 'skipped' : ''}`}>
      <span className="name">
        {node.status === 'included' && node.file_id ? (
          <Link to={`/files/${node.file_id}`}>{node.name}</Link>
        ) : (
          node.name + (node.type === 'directory' ? '/' : '')
        )}
      </span>
      <span className="muted">{detail} · {bytes(node.size)}</span>
    </div>
  )
}
