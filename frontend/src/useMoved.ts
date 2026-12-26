import type { OnNodesChange } from '@xyflow/react'
import { useCallback, useState } from 'react'

type Places = Record<string, { x: number; y: number }>
const NONE: Places = {}

/** Where the reader has dragged boxes to. A new drawing starts from its own layout again. */
export function useMoved(drawing: unknown): { moved: Places; onNodesChange: OnNodesChange; reset: () => void } {
  const [state, setState] = useState<{ drawing: unknown; places: Places }>({ drawing, places: NONE })
  const moved = state.drawing === drawing ? state.places : NONE
  const onNodesChange: OnNodesChange = useCallback((changes) => {
    const next = changes.getByType('position').flatMap((c) => (c.position ? [[c.id, c.position] as const] : []))
    if (next.length)
      setState((old) => ({ drawing, places: { ...(old.drawing === drawing ? old.places : NONE), ...Object.fromEntries(next) } }))
  }, [drawing])
  const reset = useCallback(() => setState({ drawing, places: NONE }), [drawing])
  return { moved, onNodesChange, reset }
}
