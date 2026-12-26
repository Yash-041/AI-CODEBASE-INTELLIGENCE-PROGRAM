import type { CallSite, GraphNode, Relationship, SymbolDetail } from './api'
import { count, fileName, plural } from './format'
import { STEP, type Step, type Tone, type Wire } from './graph'

/** One step of a flow. The same function can appear more than once, so steps have their own key. */
export interface FlowStep {
  key: string
  parent: string | null
  kind: string
  name: string
  node?: GraphNode // code in this repository
  line?: number // where the step before it calls this one
  tone: Tone
  word: string // on the line: "passes on", "possible"
  repeats?: boolean // already on the way here
  canOpen: boolean
  open: boolean
  number?: number
  lost?: CallSite[] // calls that could not be followed
}

const MOST = 14 // calls shown for one function
const QUIET = new Set(['builtins', 'globals'])

export interface FlowInput {
  start: GraphNode
  handler?: GraphNode // when the start is a route
  before: (Relationship & { type: string })[]
  symbol: (id: string) => SymbolDetail | undefined
  certainty: (from: string, to: string) => number
  toggled: Map<string, boolean>
}

/** Follows calls in the order in which they are written. `wanted` lists the functions still to load. */
export function follow({ start, handler, before, symbol, certainty, toggled }: FlowInput) {
  const steps: FlowStep[] = []
  const wanted = new Set<string>()
  const open = (step: FlowStep, ancestors: string[], depth: number) => {
    steps.push(step)
    const { node } = step
    if (!node || !step.canOpen) return
    step.open = toggled.get(step.key) ?? depth < 2
    if (!step.open) return
    wanted.add(node.id)
    const detail = symbol(node.id)
    if (!detail) return
    const way = [...ancestors, node.id]
    const seen = new Set<string>()
    const lost: CallSite[] = []
    const packages = new Map<string, CallSite[]>()
    let shown = 0
    const add = (child: Omit<FlowStep, 'key' | 'parent' | 'open'> & { id: string }) => {
      const { id, ...rest } = child
      open({ ...rest, key: `${step.key} > ${id}`, parent: step.key, open: false }, way, depth + 1)
    }
    for (const call of detail.calls) {
      if (call.resolution === 'unresolved') lost.push(call)
      else if (call.resolution === 'external') {
        const name = call.detail ?? 'outside code'
        if (QUIET.has(name)) continue
        if (!packages.has(name)) packages.set(name, [])
        packages.get(name)!.push(call)
      } else if (call.target && !seen.has(call.target.id)) {
        seen.add(call.target.id)
        if (++shown > MOST) continue
        const repeats = way.includes(call.target.id)
        const sure = certainty(node.id, call.target.id) >= 0.75
        add({
          id: call.target.id, kind: call.target.kind, name: call.target.name, node: call.target, line: call.line, repeats,
          tone: call.kind === 'ref' || !sure ? 'uncertain' : 'direct',
          word: call.kind === 'ref' ? 'passes on' : !sure ? 'possible' : '',
          canOpen: call.target.kind !== 'file' && !repeats,
        })
      }
    }
    if (shown > MOST) add({ id: 'more', kind: 'more', name: `${count(shown - MOST)} more calls`, tone: 'plain', word: '', canOpen: false })
    if (packages.size)
      add({
        id: 'outside', kind: 'external', name: [...packages.keys()].slice(0, 3).join(', ') + (packages.size > 3 ? ` +${packages.size - 3}` : ''),
        line: [...packages.values()][0][0].line, tone: 'outside', word: '', canOpen: false, lost: [...packages.values()].flat(),
      })
    if (lost.length)
      add({ id: 'lost', kind: 'lost', name: `${plural(lost.length, 'call')} not followed`, line: lost[0].line, tone: 'uncertain', word: '', canOpen: false, lost })
  }

  for (const [i, item] of before.slice(0, 5).entries())
    steps.push({
      key: `before ${i}`, parent: null, kind: item.node.kind, name: item.node.name, node: item.node, line: item.evidence[0].line,
      tone: item.confidence < 0.75 ? 'uncertain' : 'indirect', word: item.type === 'REQUESTS' ? 'HTTP' : '', canOpen: false, open: false,
    })
  const root: FlowStep = {
    key: 'start', parent: null, kind: start.kind, name: start.name, node: start, tone: 'source', word: '',
    canOpen: start.kind !== 'route', open: true,
  }
  if (start.kind === 'route') {
    steps.push(root)
    if (handler)
      open({
        key: 'start > handler', parent: 'start', kind: handler.kind, name: handler.name, node: handler, tone: 'direct', word: '',
        canOpen: true, open: true,
      }, [start.id], 0)
  } else open(root, [], 0)
  steps.filter((s) => s.node && !s.key.startsWith('before')).forEach((s, i) => (s.number = i + 1))
  return { steps, wanted: [...wanted] }
}

const COLUMN = STEP.width + 60
const ROW = STEP.height + 14

/** Left to right by depth, top to bottom in the order of the calls. */
export function flowGraph(steps: FlowStep[]): { steps: Step[]; wires: Wire[] } {
  const children = new Map<string, FlowStep[]>()
  for (const s of steps) if (s.parent) children.set(s.parent, [...(children.get(s.parent) ?? []), s])
  const at = new Map<string, { x: number; y: number }>()
  let bottom = 0
  const place = (step: FlowStep, depth: number): number => {
    const ys = (children.get(step.key) ?? []).map((child) => place(child, depth + 1))
    const y = ys.length ? (ys[0] + ys.at(-1)!) / 2 : bottom++ * ROW
    at.set(step.key, { x: depth * COLUMN, y })
    return y
  }
  const root = steps.find((s) => s.key === 'start')!
  const middle = place(root, 0)
  const before = steps.filter((s) => s.key.startsWith('before'))
  before.forEach((s, i) => at.set(s.key, { x: -COLUMN, y: middle + (i - (before.length - 1) / 2) * ROW }))
  return {
    steps: steps.map((s) => ({
      id: s.key, ...at.get(s.key)!, kind: s.kind, name: s.name, tone: s.tone,
      note: s.node?.path ? fileName(s.node.path) : s.kind === 'external' ? 'outside this repository' : s.kind === 'lost' ? 'the source does not say' : 'open the function to see all',
      badge: s.repeats ? 'repeats' : s.number ? `${s.number}` : undefined,
      order: at.get(s.key)!.x / COLUMN + 1,
      open: s.canOpen && !(s.key === 'start') ? s.open : undefined,
    })),
    wires: [
      ...before.map((s) => ({ source: s.key, target: 'start', tone: s.tone, label: s.word || undefined })),
      ...steps.filter((s) => s.parent).map((s) => ({ source: s.parent!, target: s.key, tone: s.tone, label: s.word || undefined })),
    ],
  }
}
