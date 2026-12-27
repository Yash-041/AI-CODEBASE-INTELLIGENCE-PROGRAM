import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { CornerDownLeft, FolderGit2, Search, Settings, type LucideIcon } from 'lucide-react'
import { useDeferredValue, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from './api'
import { lineLink } from './format'
import { KindIcon } from './icons'
import { SECTIONS } from './sections'
import { Dialog } from './ui'
import { lastView, repositoriesQuery, type useWorkspace } from './workspace'

interface Entry { key: string; text: string; note?: string; icon?: LucideIcon; kind?: string; to: string }

/** Goes anywhere: sections, repositories, and any file, definition or route of the scan. */
export function CommandPalette({ open, onClose, work }: {
  open: boolean
  onClose: () => void
  work: ReturnType<typeof useWorkspace>
}) {
  return (
    <Dialog open={open} onClose={onClose} title="Search" hideTitle className="palette">
      <Palette onClose={onClose} work={work} />
    </Dialog>
  )
}

function Palette({ onClose, work }: { onClose: () => void; work: ReturnType<typeof useWorkspace> }) {
  const navigate = useNavigate()
  const [text, setText] = useState('')
  const [at, setAt] = useState(0)
  const list = useRef<HTMLUListElement>(null)
  const q = useDeferredValue(text.trim())
  const repositories = useQuery(repositoriesQuery)
  const hits = useQuery({
    queryKey: ['map-search', work.run?.id, q],
    queryFn: () => api.mapSearch(work.run!.id, q),
    enabled: !!work.run && q.length > 1,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  })

  const matches = (words: string) => words.toLowerCase().includes(q.toLowerCase())
  const pages: Entry[] = [
    ...(work.repo ? SECTIONS.map((s) => ({ key: `s ${s.key}`, text: s.text, icon: s.icon, note: work.repo!.name, to: lastView(work, s.key) })) : []),
    ...(repositories.data ?? []).filter((r) => r.id !== work.id).map((r) => (
      { key: r.id, text: `${r.owner}/${r.name}`, icon: FolderGit2, note: 'Repository', to: `/repositories/${r.id}` }
    )),
    { key: 'settings', text: 'Settings', icon: Settings, to: '/settings' },
  ].filter((e) => matches(e.text))
  const code: Entry[] = q.length > 1
    ? (hits.data ?? []).map((h) => ({
        key: `${h.id} ${h.name}`, text: h.name, kind: h.kind, note: `${h.path}${h.line ? `:${h.line}` : ''}`,
        to: h.line ? lineLink(h.file_id, h.line) : `/files/${h.file_id}`,
      }))
    : []
  const entries = [...pages, ...code]
  const active = Math.min(at, entries.length - 1)
  useEffect(() => {
    list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' })
  }, [active])

  const go = (entry: Entry | undefined) => {
    if (!entry) return
    onClose()
    navigate(entry.to)
  }
  return (
    <>
      <div className="palette-input">
        <Search aria-hidden="true" />
        <input
          autoFocus role="combobox" aria-expanded="true" aria-controls="palette-list" aria-label="Search"
          aria-activedescendant={entries.length ? `entry-${active}` : undefined}
          placeholder={work.run ? `Files, functions and routes in ${work.repo?.name}` : 'Go to'}
          value={text}
          onChange={(event) => {
            setText(event.target.value)
            setAt(0)
          }}
          onKeyDown={(event) => {
            const step = { ArrowDown: 1, ArrowUp: -1 }[event.key]
            if (step && entries.length) {
              event.preventDefault()
              setAt((active + step + entries.length) % entries.length)
            } else if (event.key === 'Enter') {
              event.preventDefault()
              go(entries[active])
            }
          }}
        />
        <kbd>Esc</kbd>
      </div>
      <ul id="palette-list" role="listbox" aria-label="Results" ref={list}>
        {entries.map((entry, i) => (
          <li
            key={entry.key} id={`entry-${i}`} role="option" aria-selected={i === active}
            onPointerMove={() => i !== active && setAt(i)} onClick={() => go(entry)}
          >
            {entry.icon ? <entry.icon aria-hidden="true" /> : <KindIcon kind={entry.kind!} />}
            <span className={entry.kind ? 'mono' : ''}>{entry.text}</span>
            <span className="muted">{entry.note}</span>
            <CornerDownLeft className="enter" aria-hidden="true" />
          </li>
        ))}
        {entries.length === 0 && (
          <li className="muted" role="option" aria-selected="false">{hits.isFetching ? 'Searching' : 'Nothing found'}</li>
        )}
      </ul>
    </>
  )
}
