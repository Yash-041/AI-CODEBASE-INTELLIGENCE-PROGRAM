import { useMemo, useState } from 'react'
import type { Impact, ImpactNode } from './api'
import { GraphCanvas } from './GraphCanvas'
import { impactGraph, trail } from './impact'

/** The change at the left and everything that it reaches, by distance. */
export default function ImpactGraph({ impact, nodes = impact.nodes, grouped = false, selected, onSelect, still }: {
  impact: Impact
  nodes?: ImpactNode[]
  grouped?: boolean
  selected?: string | null
  onSelect?: (id: string | null) => void
  still?: boolean
}) {
  const [own, setOwn] = useState<string | null>(null)
  const picked = onSelect ? (selected ?? null) : own
  const graph = useMemo(() => impactGraph(impact, nodes, grouped), [impact, nodes, grouped])
  const lit = useMemo(() => {
    if (!picked || !graph.steps.some((s) => s.id === picked) || picked.startsWith('more ')) return null
    if (picked === impact.node.id) return null
    if (!grouped) return new Set([impact.node.id, ...trail(nodes, picked).map((n) => n.id)])
    const back = new Map(graph.wires.map((w) => [w.target, w.source]))
    const way = new Set([impact.node.id])
    for (let at: string | undefined = picked; at && !way.has(at); at = back.get(at)) way.add(at)
    return way
  }, [picked, graph, impact, nodes, grouped])
  return (
    <GraphCanvas
      {...graph} label={`What a change to ${impact.node.name} reaches`} selected={picked} lit={lit}
      onSelect={(id) => !id?.startsWith('more ') && (onSelect ?? setOwn)(id)} still={still}
    />
  )
}
