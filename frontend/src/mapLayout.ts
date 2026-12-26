import ELK, { type ElkExtendedEdge, type ElkNode } from 'elkjs/lib/elk-api'
import ElkWorker from 'elkjs/lib/elk-worker.min.js?worker'
import type { Architecture, MapEdge, MapNode } from './api'
import { edgeId, linkLabel, linkLook } from './format'

const BOX = { width: 212, height: 78 }
export const SMALL = { width: 212, height: 40 } // for boxes without links, and in crowds
const GAP = 22
const SMALL_GAP = 12
const PADDING = 28
const HEADER = 52

export interface Point { x: number; y: number }
export interface Layout {
  boxes: Map<string, Point & { width: number; height: number }> // relative to the parent
  routes: Map<string, { points: Point[]; label?: Point }> // on the whole map; label: its centre
}

/** One arrow on the map. It may stand for several links. */
export interface Line {
  id: string
  source: string // a box or a crowd
  target: string
  edges: MapEdge[] // the first gives the arrow its look
  twoWay: boolean
  shared: boolean // by several boxes of a crowd
  forward: boolean // follows the usual order of the layers
}
export interface Drawing {
  lines: Line[]
  crowds: Map<string, MapNode[]> // by id: boxes drawn as one block, and the arrows that they share
}

const ORDER = ['frontend', 'backend', 'data']
const CROWD = 9 // fewer boxes than this fit in a column
const parentIn = (byId: Map<string, MapNode>, node: MapNode) =>
  // A filter may hide the parent but not the child.
  node.parent && byId.has(node.parent) ? node.parent : null

/** Many boxes in one frame without links between them. */
function findCrowds(nodes: MapNode[], edges: MapEdge[]): Drawing['crowds'] {
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const chain = (id: string) => {
    const result = []
    for (let at: string | null = id; at; at = parentIn(byId, byId.get(at)!)) result.push(at)
    return result
  }
  const linked = new Set<string>()
  const related = new Set<string>()
  for (const { source, target } of edges) {
    const [from, to] = [chain(source), chain(target)]
    linked.add(source).add(target)
    const common = from.find((id) => to.includes(id))
    for (const side of [from, to]) {
      const child = common ? side[side.indexOf(common) - 1] : side.at(-1)
      if (child) related.add(child)
    }
  }
  const crowds: Drawing['crowds'] = new Map()
  for (const node of nodes) {
    if (node.open || !linked.has(node.id) || related.has(node.id)) continue
    const id = `crowd of ${parentIn(byId, node) ?? 'the map'}`
    crowds.set(id, [...(crowds.get(id) ?? []), node])
  }
  return new Map([...crowds].filter(([, members]) => members.length >= CROWD))
}

/**
 * Turns links into as few arrows as possible. Code that depends on each other gets one arrow with
 * two heads, and the boxes of a crowd share one arrow for each target.
 */
export function draw(nodes: MapNode[], edges: MapEdge[]): Drawing {
  const crowds = findCrowds(nodes, edges)
  const crowdOf = new Map([...crowds].flatMap(([id, members]) => members.map((n) => [n.id, id])))
  const rank = new Map(nodes.map((n) => [n.id, ORDER.indexOf(n.layer ?? '')]))
  const byId = new Map(edges.map((e) => [edgeId(e), e]))
  const total = (e: MapEdge) => Object.values(e.types).reduce((a, b) => a + b, 0)
  const plain = (e: MapEdge) => ['code', 'IMPORTS'].includes(linkLook(e.types))
  const lines = new Map<string, Line>()
  for (const edge of edges) {
    const [from, to] = [rank.get(edge.source)!, rank.get(edge.target)!]
    const ordered = from >= 0 && to >= 0 && from !== to
    let back = byId.get(edgeId({ source: edge.target, target: edge.source }))
    if (back && !(plain(edge) && plain(back))) back = undefined
    const first = ordered
      ? from < to
      : !back || total(edge) > total(back) || (total(edge) === total(back) && edge.source < edge.target)
    if (back && !first) continue // drawn with the other one
    const source = crowdOf.get(edge.source) ?? edge.source
    const target = crowdOf.get(edge.target) ?? edge.target
    const shared = source !== edge.source || target !== edge.target
    const id = shared ? `${source} > ${target} ${linkLook(edge.types)}` : edgeId(edge)
    const line = lines.get(id) ?? {
      id, source, target, edges: [], twoWay: false, shared, forward: ordered && from < to,
    }
    line.edges.push(edge, ...(back ? [back] : []))
    line.twoWay ||= !!back
    lines.set(id, line)
  }
  return { lines: [...lines.values()], crowds }
}

const MAX_LABELS = 8

/** The word on each arrow. With many, only requests keep theirs; the legend explains the rest. */
export function labeller(lines: Line[]): (edge: MapEdge) => string {
  const few = lines.filter((l) => linkLabel(l.edges[0].types)).length <= MAX_LABELS
  return (e) => (few || linkLook(e.types) === 'REQUESTS' ? linkLabel(e.types) : '')
}

const elk = new ELK({ workerFactory: () => new ElkWorker() })

// Every frame needs these; they are not inherited.
const SPACING = {
  'elk.spacing.nodeNode': `${GAP}`,
  'elk.spacing.edgeNode': '18',
  'elk.spacing.edgeEdge': '12',
  'elk.layered.spacing.nodeNodeBetweenLayers': '64',
  'elk.layered.spacing.edgeNodeBetweenLayers': '22',
  'elk.layered.spacing.edgeEdgeBetweenLayers': '12',
}
const OPTIONS = {
  ...SPACING,
  'elk.algorithm': 'layered',
  'elk.direction': 'RIGHT',
  'elk.hierarchyHandling': 'INCLUDE_CHILDREN',
  'elk.edgeRouting': 'ORTHOGONAL',
  'elk.json.edgeCoords': 'ROOT',
  'elk.layered.mergeEdges': 'true',
  'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
  'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
  'elk.layered.thoroughness': '20',
}

/** Places boxes from left to right along their links, and routes the links around the boxes. */
export async function layout(
  nodes: MapNode[], { lines, crowds }: Drawing, label: (edge: MapEdge) => string,
): Promise<Layout> {
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const children = new Map<string | null, MapNode[]>()
  for (const node of nodes) {
    const parent = parentIn(byId, node)
    children.set(parent, [...(children.get(parent) ?? []), node])
  }
  const linked = new Set(lines.flatMap((line) => line.edges).flatMap((e) => [e.source, e.target]))
  const grids = new Map<string, { members: MapNode[]; columns: number }>()

  const crowded = new Set([...crowds.values()].flat())
  const grid = (id: string, members: MapNode[], shape: number): ElkNode => {
    const columns = Math.max(1, Math.round(Math.sqrt(members.length * shape)))
    const rows = Math.ceil(members.length / columns)
    grids.set(id, { members, columns })
    return {
      id,
      width: columns * (SMALL.width + SMALL_GAP) - SMALL_GAP,
      height: rows * (SMALL.height + SMALL_GAP) - SMALL_GAP,
    }
  }

  const contents = (parent: string | null): ElkNode[] => {
    const members = children.get(parent) ?? []
    const plain = (n: MapNode) => !children.has(n.id) && !linked.has(n.id)
    const result: ElkNode[] = members.filter((n) => !plain(n) && !crowded.has(n)).map((node) =>
      children.has(node.id)
        ? {
            id: node.id,
            children: contents(node.id),
            layoutOptions: {
              ...SPACING,
              // Room for the title.
              'elk.nodeSize.constraints': '[MINIMUM_SIZE]',
              'elk.nodeSize.minimum': `(${node.label.length * 9 + 170}, 0)`,
              'elk.padding': `[top=${HEADER},left=${PADDING},bottom=${PADDING},right=${PADDING}]`,
            },
          }
        : { id: node.id, ...BOX },
    )
    const crowd = `crowd of ${parent ?? 'the map'}`
    if (crowds.has(crowd)) result.push(grid(crowd, crowds.get(crowd)!, 0.4))
    // Boxes without links would form one long column. They share a grid instead.
    const alone = members.filter(plain)
    if (alone.length > 0) result.push(grid(`grid of ${parent ?? 'the map'}`, alone, 0.25))
    return result
  }

  const graph = await elk.layout({
    id: 'root',
    layoutOptions: OPTIONS,
    children: contents(null),
    edges: lines.map(({ id, source, target, edges, forward }): ElkExtendedEdge => {
      const text = label(edges[0])
      return {
        id,
        sources: [source],
        targets: [target],
        layoutOptions: { 'elk.layered.priority.direction': forward ? '10' : '1' },
        labels: text
          ? [{ text, width: text.length * 7 + 14, height: 20, layoutOptions: { 'elk.edgeLabels.inline': 'true' } }]
          : [],
      }
    }),
  })

  const boxes: Layout['boxes'] = new Map()
  const read = (parent: ElkNode) => {
    for (const { id, x = 0, y = 0, width = 0, height = 0, ...rest } of parent.children ?? []) {
      const block = grids.get(id)
      block?.members.forEach((node, i) =>
        boxes.set(node.id, {
          x: x + (i % block.columns) * (SMALL.width + SMALL_GAP),
          y: y + Math.floor(i / block.columns) * (SMALL.height + SMALL_GAP),
          ...SMALL,
        }),
      )
      if (!block) boxes.set(id, { x, y, width, height })
      read({ id, ...rest })
    }
  }
  read(graph)
  const routes: Layout['routes'] = new Map()
  for (const { id, sections, labels } of graph.edges ?? []) {
    if (!sections?.length) continue
    const { startPoint, bendPoints = [], endPoint } = sections[0]
    const label = labels?.[0]
    routes.set(id, {
      points: [startPoint, ...bendPoints, endPoint],
      label: label && {
        x: (label.x ?? 0) + (label.width ?? 0) / 2,
        y: (label.y ?? 0) + (label.height ?? 0) / 2,
      },
    })
  }
  return { boxes, routes }
}

/** Where the word on an arrow goes. */
export function labelSpot({ points, label }: { points: Point[]; label?: Point }): Point {
  if (label) return label
  const i = Math.floor(points.length / 2)
  return { x: (points[i].x + points[i - 1].x) / 2, y: (points[i].y + points[i - 1].y) / 2 }
}

/** A line through the points with rounded corners, as SVG. */
export function roundedPath(points: Point[], radius = 10): string {
  const toward = (from: Point, to: Point, by: number) => {
    const length = Math.hypot(to.x - from.x, to.y - from.y) || 1
    return `${from.x + ((to.x - from.x) * by) / length} ${from.y + ((to.y - from.y) * by) / length}`
  }
  return points
    .map((at, i) => {
      if (i === 0) return `M ${at.x} ${at.y}`
      if (i === points.length - 1) return `L ${at.x} ${at.y}`
      const [before, after] = [points[i - 1], points[i + 1]]
      const r = Math.min(
        radius,
        Math.hypot(at.x - before.x, at.y - before.y) / 2,
        Math.hypot(at.x - after.x, at.y - after.y) / 2,
      )
      return `L ${toward(at, before, r)} Q ${at.x} ${at.y} ${toward(at, after, r)}`
    })
    .join(' ')
}

/** What is left of the map when some layers and links are switched off. */
export function filter(
  data: Architecture | undefined, hiddenLayers: Set<string>, hiddenTypes = new Set<string>(), minimum = 0,
): { nodes: MapNode[]; edges: MapEdge[] } {
  if (!data) return { nodes: [], edges: [] }
  let nodes = data.nodes.filter((n) => !n.layer || !hiddenLayers.has(n.layer))
  // An open group whose content is hidden would be an empty frame.
  for (;;) {
    const parents = new Set(nodes.map((n) => n.parent))
    const kept = nodes.filter((n) => !n.open || parents.has(n.id))
    if (kept.length === nodes.length) break
    nodes = kept
  }
  const present = new Set(nodes.map((n) => n.id))
  const edges = data.edges.flatMap((e) => {
    if (!present.has(e.source) || !present.has(e.target)) return []
    const types = Object.fromEntries(
      Object.entries(e.types).filter(([t]) => !hiddenTypes.has(t) && e.confidence[t] >= minimum),
    )
    return Object.keys(types).length ? [{ ...e, types }] : []
  })
  return { nodes, edges }
}

/** The shortest way along links from one box to another, or null. */
export function findPath(edges: MapEdge[], from: string, to: string): string[] | null {
  const next = new Map<string, string[]>()
  for (const e of edges) next.set(e.source, [...(next.get(e.source) ?? []), e.target])
  const cameFrom = new Map<string, string | null>([[from, null]])
  const queue = [from]
  for (const at of queue) {
    if (at === to) {
      const path = []
      for (let step: string | null = to; step !== null; step = cameFrom.get(step) ?? null)
        path.unshift(step)
      return path
    }
    for (const target of next.get(at) ?? [])
      if (!cameFrom.has(target)) {
        cameFrom.set(target, at)
        queue.push(target)
      }
  }
  return null
}
