import { useState, useSyncExternalStore, type CSSProperties } from 'react'

const BELOW = '(max-width: 1180px)' // as in pages.css: beside a list, the panel then lies under the picture
const watch = (changed: () => void) => {
  const query = matchMedia(BELOW)
  query.addEventListener('change', changed)
  return () => query.removeEventListener('change', changed)
}
const stored = (key: string, other: unknown) => {
  try {
    return JSON.parse(localStorage.getItem(key) ?? 'null') ?? other
  } catch {
    return other
  }
}

/**
 * A pane at the side of a page, whose size and visibility are kept for each page.
 * `base` starts the names of its variables, which the grids inside inherit. `frame` goes on the grid around it and `<Splitter>` into that grid. `under`: on small windows it lies below.
 */
export function usePane(name: string, side: 'left' | 'right', { least = 220, under = false, base = side === 'left' ? '--list' : '--panel' } = {}) {
  const key = `codereveal:pane:${name}`
  const [open, setOpen] = useState<boolean>(() => stored(key, {}).open !== false)
  const [sizes, setSizes] = useState<{ width?: number; height?: number }>(() => {
    const { width, height } = stored(key, {})
    return { width, height }
  })
  const small = useSyncExternalStore(watch, () => matchMedia(BELOW).matches)
  const axis = under && small ? 'height' as const : 'width' as const
  const save = (next: { open?: boolean; width?: number; height?: number }) =>
    localStorage.setItem(key, JSON.stringify({ open, ...sizes, ...next }))
  const px = (size?: number) => (size ? `${size}px` : undefined)
  return {
    side, axis, open, least: axis === 'height' ? 120 : least, variable: `${base}-${axis}`, size: sizes[axis],
    toggle: (to: boolean) => {
      setOpen(to)
      save({ open: to })
    },
    /** Without a size it goes back to its own. */
    resize: (to?: number) => {
      setSizes({ ...sizes, [axis]: to })
      setOpen(true)
      save({ open: true, [axis]: to })
    },
    frame: {
      [`data-${base.slice(2)}`]: open,
      style: { [`${base}-width`]: px(sizes.width), [`${base}-height`]: px(sizes.height) } as CSSProperties,
    },
  }
}
export type Pane = ReturnType<typeof usePane>
