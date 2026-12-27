import { flushSync } from 'react-dom'
import { calm } from './tour'

/** A ref. The first time the element is in view it gets `data-seen`, which starts its entrance in motion.css. */
export const seen = (element: HTMLElement | null) => {
  if (!element || 'seen' in element.dataset) return
  const show = () => void (element.dataset.seen = '')
  const { top, bottom } = element.getBoundingClientRect()
  if (top < innerHeight && bottom > 0) return show() // before it is painted, so that it does not blink
  const watch = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return
    show()
    watch.disconnect()
  })
  watch.observe(element)
  return () => watch.disconnect()
}

/** Draws a change of the whole page as a circle that grows from `from`. */
export function spread(change: () => void, from?: Element | null) {
  if (!document.startViewTransition || calm()) return change()
  const box = from?.getBoundingClientRect()
  const root = document.documentElement.style
  root.setProperty('--from-x', `${box ? box.left + box.width / 2 : innerWidth / 2}px`)
  root.setProperty('--from-y', `${box ? box.top + box.height / 2 : 0}px`)
  document.startViewTransition(() => flushSync(change)).ready.catch(() => {}) // skipped, for example in a hidden tab
}
