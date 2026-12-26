import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import { useDeferredValue, useState } from 'react'
import { api, type SearchHit } from './api'
import { KindIcon } from './icons'

/** Finds a file, definition or route of a scan by name. */
export function CodePicker({ runId, label, placeholder, autoFocus, large, onPick }: {
  runId: string
  label: string
  placeholder: string
  autoFocus?: boolean
  large?: boolean
  onPick: (hit: SearchHit) => void
}) {
  const [text, setText] = useState('')
  const [at, setAt] = useState(0)
  const q = useDeferredValue(text.trim())
  const hits = useQuery({
    queryKey: ['map-search', runId, q],
    queryFn: () => api.mapSearch(runId, q),
    enabled: q.length > 1,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  })
  const items = q.length > 1 ? (hits.data ?? []) : []
  const open = q.length > 1 && !!hits.data
  const pick = (hit: SearchHit | undefined) => {
    if (!hit) return
    setText('')
    onPick(hit)
  }
  return (
    <div
      className={`picker${large ? ' large' : ''}`}
      onBlur={(event) => !event.currentTarget.contains(event.relatedTarget) && setText('')}
    >
      <Search aria-hidden="true" />
      <input
        type="search" role="combobox" aria-expanded={open} aria-controls="picker-list" aria-label={label}
        aria-activedescendant={items.length ? `hit-${at}` : undefined}
        placeholder={placeholder} autoFocus={autoFocus} value={text}
        onChange={(event) => {
          setText(event.target.value)
          setAt(0)
        }}
        onKeyDown={(event) => {
          const step = { ArrowDown: 1, ArrowUp: -1 }[event.key]
          if (step && items.length) {
            event.preventDefault()
            setAt((at + step + items.length) % items.length)
          } else if (event.key === 'Enter') {
            event.preventDefault()
            pick(items[at])
          } else if (event.key === 'Escape') setText('')
        }}
      />
      {open && (
        <ul id="picker-list" role="listbox" aria-label="Matches" onMouseDown={(event) => event.preventDefault()}>
          {items.map((hit, i) => (
            <li
              key={`${hit.id} ${i}`} id={`hit-${i}`} role="option" aria-selected={i === at}
              onPointerMove={() => i !== at && setAt(i)} onClick={() => pick(hit)}
            >
              <KindIcon kind={hit.kind} />
              <span className="mono">{hit.name}</span>
              <span className="muted">{hit.path}{hit.line ? `:${hit.line}` : ''}</span>
            </li>
          ))}
          {!items.length && <li className="muted" role="option" aria-selected="false">Nothing on the map has that name</li>}
        </ul>
      )}
      {hits.error && <p className="error" role="alert">{hits.error.message}</p>}
    </div>
  )
}
