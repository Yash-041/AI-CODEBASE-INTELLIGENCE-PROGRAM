import { useEffect, useRef, type ReactNode } from 'react'
import './vendor/ui-generation.css'

/** Draws the picture dot by dot the first time it appears. */
export function Reveal({ play = true, children }: { play?: boolean; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!play) return
    let stop = () => {}
    let gone = false
    const start = async () => {
      const picture = box.current?.querySelector<HTMLElement>('.picture')
      if (!picture) return
      watch.disconnect()
      // The dots are drawn over the page, so a picture that scrolls inside its frame would widen a phone's page
      if (picture.offsetWidth > box.current!.offsetWidth) return
      const [{ generate }] = await Promise.all([import('./vendor/ui-generation.js'), document.fonts.ready])
      if (!gone) stop = generate(picture, { variant: 'generation', duration: 1800 }).cancel
    }
    const watch = new MutationObserver(start)
    watch.observe(box.current!, { childList: true, subtree: true })
    start()
    return () => {
      gone = true
      watch.disconnect()
      stop()
    }
  }, [play])
  return <div ref={box}>{children}</div>
}
