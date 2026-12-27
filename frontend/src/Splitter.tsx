import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp } from 'lucide-react'
import { useRef, type KeyboardEvent, type PointerEvent } from 'react'
import type { Pane } from './usePane'

const MOST = 0.7 // of the room that the pane shares, as in pages.css

/**
 * The edge between a pane and the rest, as in an editor: drag it to resize, drag it shut to hide the pane, and
 * double-click it for the usual size. `button` shows an arrow on it that hides the pane or brings it back.
 */
export function Splitter({ pane, label, most = Infinity, rest = 0, button = true }: {
  pane: Pane
  label: string
  most?: number
  rest?: number // what stays for the other side at least
  button?: boolean
}) {
  const { side, axis, open, least, variable, size } = pane
  const bar = useRef<HTMLDivElement>(null)
  const wanted = useRef<number | null>(null)
  const frame = () => bar.current!.parentElement!
  const limit = (to: number) => {
    const { width, height } = frame().getBoundingClientRect()
    const room = axis === 'width' ? width : height
    return Math.round(Math.max(least, Math.min(most, room * MOST, room - rest, to)))
  }
  const now = () => {
    const [edge, all] = [bar.current!.getBoundingClientRect(), frame().getBoundingClientRect()]
    return axis === 'height' ? all.bottom - edge.bottom + edge.height / 2
      : side === 'left' ? edge.left + edge.width / 2 - all.left : all.right - edge.right + edge.width / 2
  }
  const move = (event: PointerEvent) => {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return
    const all = frame().getBoundingClientRect()
    const to = axis === 'height' ? all.bottom - event.clientY : side === 'left' ? event.clientX - all.left : all.right - event.clientX
    if (to < least / 2) {
      if (open) pane.toggle(false)
      wanted.current = null
    } else {
      // The page is drawn again only at the end; until then the style alone follows the pointer.
      if (!open) pane.toggle(true)
      wanted.current = limit(to)
      frame().style.setProperty(variable, `${wanted.current}px`)
    }
  }
  const end = () => {
    if (wanted.current !== null) pane.resize(wanted.current)
    else if (size) frame().style.setProperty(variable, `${size}px`)
    else frame().style.removeProperty(variable)
    wanted.current = null
  }
  const [less, more] = axis === 'height' ? ['ArrowDown', 'ArrowUp'] : side === 'left' ? ['ArrowLeft', 'ArrowRight'] : ['ArrowRight', 'ArrowLeft']
  const keys = (event: KeyboardEvent) => {
    if (event.key === 'Enter') pane.toggle(!open)
    else if (open && (event.key === less || event.key === more)) pane.resize(limit(now() + (event.key === more ? 24 : -24)))
    else return
    event.preventDefault()
  }
  const Arrow = axis === 'height' ? (open ? ChevronDown : ChevronUp) : (side === 'left') === open ? ChevronLeft : ChevronRight
  return (
    <div className="splitter" ref={bar} data-side={side} data-axis={axis} data-open={open}>
      <div
        role="separator" tabIndex={0} aria-label={`Size: ${label}`} aria-orientation={axis === 'width' ? 'vertical' : 'horizontal'} aria-valuenow={size}
        title={open ? 'Drag to resize, double-click for the usual size' : 'Drag to open'}
        onPointerDown={(event) => {
          if (event.button) return
          event.preventDefault()
          event.currentTarget.setPointerCapture(event.pointerId)
        }}
        onPointerMove={move} onLostPointerCapture={end} onKeyDown={keys}
        onDoubleClick={() => {
          frame().style.removeProperty(variable)
          pane.resize()
        }}
      />
      {button && (
        <button aria-label={`${open ? 'Hide' : 'Show'}: ${label}`} title={`${open ? 'Hide' : 'Show'} ${label}`} aria-expanded={open} onClick={() => pane.toggle(!open)}>
          <Arrow aria-hidden="true" />
        </button>
      )}
    </div>
  )
}
