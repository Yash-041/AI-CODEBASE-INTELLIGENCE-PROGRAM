import type { Impact, ImpactNode } from './api'
import { count, plural } from './format'
import { STEP, type Heading, type Step, type Tone, type Wire } from './graph'

export const toneOf = (n: { distance: number; certain: boolean }): Tone =>
  !n.certain ? 'uncertain' : n.distance === 1 ? 'direct' : 'indirect'

const COLUMN = STEP.width + 48
const ROW = STEP.height + 12
const MOST = 12 // in a column; the lists have the rest

/** One box per file, for changes that reach too much to show every function. */
function byFile(nodes: ImpactNode[]): ImpactNode[] {
  const fileOf = new Map(nodes.map((n) => [n.id, n.file_id ?? n.id]))
  const files = new Map<string, ImpactNode>()
  for (const n of nodes) {
    // Nearest first, so the first piece found decides where the file stands.
    const id = fileOf.get(n.id)!
    const old = files.get(id)
    if (old) old.certain ||= n.certain && n.distance === old.distance
    else files.set(id, { ...n, id, kind: 'file', name: n.path ?? n.name, through: fileOf.get(n.through) ?? n.through })
  }
  return [...files.values()]
}

/** Columns by distance from the change, each box next to the one that it is reached through. */
export function impactGraph(impact: Impact, nodes: ImpactNode[], grouped: boolean) {
  const shown = grouped ? byFile(nodes) : nodes
  const columns = new Map<number, ImpactNode[]>()
  for (const n of shown) columns.set(n.distance, [...(columns.get(n.distance) ?? []), n])

  const row = new Map([[impact.node.id, 0]])
  const steps: Step[] = []
  const wires: Wire[] = []
  const headings: Heading[] = []
  const tallest = Math.max(1, ...[...columns.values()].map((c) => Math.min(c.length, MOST + 1)))
  const top = (size: number) => ((tallest - size) * ROW) / 2
  steps.push({
    id: impact.node.id, x: 0, y: top(1), kind: impact.node.kind, name: impact.node.name.split('/').at(-1)!,
    note: (impact.node.path ?? '').split('/').slice(-2).join('/'), tone: 'source',
  })
  headings.push({ id: 'hop 0', x: 0, y: -56, mark: '0', text: 'Your change', tone: 'source' })
  for (const [i, distance] of [...columns.keys()].sort((a, b) => a - b).entries()) {
    const members = columns.get(distance)!.sort((a, b) => (row.get(a.through) ?? 99) - (row.get(b.through) ?? 99))
    const x = (i + 1) * COLUMN
    headings.push({
      id: `hop ${distance}`, x, y: -56, mark: `${distance}`, tone: distance === 1 ? 'direct' : 'indirect',
      text: `${distance === 1 ? 'Direct' : `${distance} steps away`}, ${count(members.length)}`,
    })
    const visible = members.length > MOST ? members.slice(0, MOST) : members
    const size = Math.min(members.length, MOST + 1)
    visible.forEach((n, at) => {
      row.set(n.id, at)
      steps.push({
        id: n.id, x, y: top(size) + at * ROW, kind: n.kind, tone: toneOf(n), order: i + 1 + at / 4,
        name: n.kind === 'file' ? n.name.split('/').at(-1)! : n.name, note: (n.path ?? '').split('/').slice(-2).join('/'),
        badge: n.test ? 'test' : undefined,
      })
      const from = row.has(n.through) ? n.through : null
      if (from && from !== n.id) wires.push({ source: from, target: n.id, tone: toneOf(n) })
    })
    if (members.length > MOST)
      steps.push({
        id: `more ${distance}`, x, y: top(size) + MOST * ROW, kind: 'more', tone: 'plain', order: i + 4,
        name: `${count(members.length - MOST)} more`, note: 'In the list on the right',
      })
  }
  return { steps, wires, headings }
}

/** The way from the change to one place, nearest first. */
export function trail(nodes: ImpactNode[], id: string): ImpactNode[] {
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const way: ImpactNode[] = []
  for (let at = byId.get(id); at && !way.includes(at); at = byId.get(at.through)) way.unshift(at)
  return way
}

/** The result in a few sentences. Only counts what the scan found. */
export function impactSummary(impact: Impact, nodes: ImpactNode[]): string[] {
  const name = impact.node.name
  const files = new Set(nodes.map((n) => n.file_id))
  const direct = nodes.filter((n) => n.distance === 1)
  const routes = nodes.filter((n) => n.kind === 'route')
  const tests = nodes.filter((n) => n.test && n.kind !== 'file')
  const possible = nodes.filter((n) => !n.certain)
  if (!nodes.length)
    return [
      `The scan found nothing in this repository that depends on ${name}.`,
      impact.unlinked_total
        ? `${plural(impact.unlinked_total, 'call')} with the same name could not be linked, so check those first.`
        : 'It may still be reached from outside: a framework, a command line or another repository.',
    ]
  return [
    `Changing ${name} reaches ${plural(nodes.length, 'place')} in ${plural(files.size, 'file')}.`,
    `${plural(direct.length, 'place')} ${direct.length === 1 ? 'uses' : 'use'} it directly${
      nodes.length > direct.length ? `, and ${count(nodes.length - direct.length)} more are reached through ${direct.length === 1 ? 'it' : 'those'}` : ''}.`,
    ...(routes.length ? [`${plural(routes.length, 'API route')} ${routes.length === 1 ? 'is' : 'are'} on the way.`] : []),
    ...(tests.length ? [`${plural(tests.length, 'test')} ${tests.length === 1 ? 'reaches' : 'reach'} it, so run ${tests.length === 1 ? 'that' : 'those'} first.`] : []),
    ...(possible.length ? [`${count(possible.length)} of them are only possible: the file is imported, but not which part of it is used.`] : []),
    ...(impact.truncated ? ['There is more than this page can show.'] : []),
  ]
}
