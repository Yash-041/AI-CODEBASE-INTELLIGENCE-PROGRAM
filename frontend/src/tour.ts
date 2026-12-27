import { useCallback, useEffect, useRef, useState } from 'react'
import type { Place } from './api'
import { kept, useKept } from './kept'

/** The name and colour of each kind of part, in a flow and in the whole system. */
export const PARTS: Record<Place, [name: string, colour: string]> = {
  page: ['Frontend', '#2563eb'],
  server: ['Backend', '#0b8457'],
  database: ['Database', '#d9620f'],
  ai: ['AI model', '#7c3aed'],
  queue: ['Background', '#0b86ab'],
  mail: ['Mail', '#d42a78'],
  file: ['Files', '#c27a06'],
  cloud: ['External API', '#4f46e5'],
}

export const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches
/** Long enough to read the text. */
export const pause = (text: string) => Math.min(9000, 2200 + text.length * 32)
const SPEEDS = [1, 1.5, 2, 0.5]

/** Goes through steps by itself. `times` says how long each one stays, and must keep its identity. The place is kept under `name`. */
export function useTour(name: string, times: number[], start: boolean) {
  const last = times.length - 1
  const key = `tour ${name}`
  const [playing, setPlaying] = useState(() => start && !kept(key))
  const [{ at, seen }, setPlace] = useKept(key, () => ({ at: 0, seen: 0 })) // seen: the furthest step so far
  const setAt = useCallback((to: number) => setPlace((old) => ({ at: to, seen: Math.max(old.seen, to) })), [setPlace])
  const [speed, setSpeed] = useState(1)

  // The bar of the step on show fills while it plays, and the next step starts when it is full.
  // So a pause keeps its place, and a new speed applies at once.
  const bar = useRef<HTMLOListElement>(null)
  const clock = useRef<Animation | null>(null)
  useEffect(() => {
    const run = bar.current!.children[at].querySelector('i')!
      .animate([{ transform: 'scaleX(0)' }, { transform: 'scaleX(1)' }], { duration: times[at], fill: 'both' })
    run.pause()
    run.onfinish = () => (at < last ? setAt(at + 1) : setPlaying(false))
    clock.current = run
    return () => run.cancel()
  }, [at, last, times, setAt])
  useEffect(() => {
    const run = clock.current!
    run.playbackRate = speed
    if (playing) run.play()
    else if (run.playState !== 'finished') run.pause()
  }, [playing, speed, at, times])
  const go = useCallback((to: number) => {
    setPlaying(false)
    setAt(Math.max(0, Math.min(last, to)))
  }, [last, setAt])
  const over = !playing && at === last
  const toggle = useCallback(() => {
    if (over) {
      setPlace(() => ({ at: 0, seen: 0 }))
    }
    setPlaying(!playing)
  }, [over, playing, setPlace])
  return {
    at, last, seen, playing, over, speed, bar, go, toggle, stop: () => setPlaying(false),
    faster: () => setSpeed(SPEEDS[(SPEEDS.indexOf(speed) + 1) % SPEEDS.length]),
  }
}
export type Tour = ReturnType<typeof useTour>
