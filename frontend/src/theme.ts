import { useSyncExternalStore } from 'react'

export type Theme = 'dark' | 'light' | 'system'
const KEY = 'codebase-intelligence:theme'
const listeners = new Set<() => void>()
const light = matchMedia('(prefers-color-scheme: light)')

const readTheme = (): Theme => {
  const saved = localStorage.getItem(KEY)
  return saved === 'light' || saved === 'system' ? saved : 'dark'
}
const resolved = () => {
  const theme = readTheme()
  return theme === 'system' ? (light.matches ? 'light' : 'dark') : theme
}

/** Everything in the styles follows from this one attribute. */
export function applyTheme() {
  document.documentElement.dataset.theme = resolved()
  listeners.forEach((run) => run())
}
light.addEventListener('change', applyTheme)

export function setTheme(theme: Theme) {
  localStorage.setItem(KEY, theme)
  applyTheme()
}

const subscribe = (run: () => void) => {
  listeners.add(run)
  return () => void listeners.delete(run)
}
export const useTheme = () => useSyncExternalStore(subscribe, readTheme)
export const useResolvedTheme = () => useSyncExternalStore(subscribe, resolved)
