import { useCallback, useState, useSyncExternalStore } from 'react'

// State that stays while the app is open, so that a page looks the same when you come back to it.
const values = new Map<string, unknown>()
const watchers = new Set<() => void>()
const watch = (changed: () => void) => {
  watchers.add(changed)
  return () => void watchers.delete(changed)
}

export const kept = <T>(key: string): T | undefined => values.get(key) as T | undefined

/** Like useState, but kept under a name. Updates also arrive while the page is closed. */
export function useKept<T>(key: string, start: () => T) {
  const [first] = useState(start)
  const value = useSyncExternalStore(watch, () => kept<T>(key) ?? first)
  const change = useCallback((update: (old: T) => T) => {
    values.set(key, update(kept<T>(key) ?? first))
    for (const changed of watchers) changed()
  }, [key, first])
  return [value, change] as const
}
