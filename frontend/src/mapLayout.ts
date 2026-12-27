import ELK, { type ElkExtendedEdge, type ElkNode } from 'elkjs/lib/elk-api'
import ElkWorker from 'elkjs/lib/elk-worker.min.js?worker'
import type { Architecture, MapEdge, MapNode } from './api'
import { edgeId, linkLabel, linkLook } from './format'

const BOX = { width: 212, height: 84 }
export const SMALL = { width: 212, height: 40 } // for boxes without links
const GAP = 22
const LANE = 14 // between two lines on the side of a box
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
  source: string
  target: string
  edges: MapEdge[] // the first gives the arrow its look; the second goes back
  twoWay: boolean
  forward: boolean // follows the usual order of the layers
  hue: number // its colour, to tell it from the lines around it
}

const ORDER = ['frontend', 'backend', 'data']
const parentIn = (byId: Map<string, MapNode>, node: MapNode) =>
  // A filter may hide the parent but not the child.
  node.parent && byId.has(node.parent) ? node.parent : null

/** One arrow for each pair of boxes. Code that depends on each other gets one with two heads. */
export function draw(nodes: MapNode[], edges: MapEdge[]): Line[] {
  const rank = new Map(nodes.map((n) => [n.id, ORDER.indexOf(n.layer ?? '')]))
  const byId = new Map(edges.map((e) => [edgeId(e), e]))
  const total = (e: MapEdge) => Object.values(e.types).reduce((a, b) => a + b, 0)
  const plain = (e: MapEdge) => ['code', 'IMPORTS'].includes(linkLook(e.types))
  const lines: Line[] = []
  for (const edge of edges) {
    const [from, to] = [rank.get(edge.source)!, rank.get(edge.target)!]
    const ordered = from >= 0 && to >= 0 && from !== to
    let back = byId.get(edgeId({ source: edge.target, target: edge.source }))
    if (back && !(plain(edge) && plain(back))) back = undefined
    const first = ordered
      ? from < to
      : !back || total(edge) > total(back) || (total(edge) === total(back) && edge.source < edge.target)
    if (back && !first) continue // drawn with the other one
    lines.push({
      id: edgeId(edge), source: edge.source, target: edge.target, edges: back ? [edge, back] : [edge],
      twoWay: !!back, forward: ordered && from < to, hue: 0,
    })
  }
  return colour(lines)
}

export const HUES = 11 // as many as .hue-* in map.css

/** Lines that meet at a box get different colours, and every colour is used about equally often. */
function colour(lines: Line[]): Line[] {
  lines.forEach((line, i) => {
    const cost = Array.from({ length: HUES }, () => 0)
    for (const other of lines.slice(0, i)) {
      const ends = [other.source, other.target]
      cost[other.hue] += ends.includes(line.source) || ends.includes(line.target) ? 100 : 1
    }
    line.hue = cost.indexOf(Math.min(...cost))
  })
  return lines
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
  'elk.layered.mergeEdges': 'false', // a shared stretch could show only one of the colours
  'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
  'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
  'elk.layered.thoroughness': '20',
}

/** Places boxes from left to right along their links, and routes the links around the boxes. */
export async function layout(
  nodes: MapNode[], lines: Line[], label: (edge: MapEdge) => string,
): Promise<Layout> {
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const children = new Map<string | null, MapNode[]>()
  for (const node of nodes) {
    const parent = parentIn(byId, node)
    children.set(parent, [...(children.get(parent) ?? []), node])
  }
  const linked = new Set(lines.flatMap((line) => line.edges).flatMap((e) => [e.source, e.target]))
  // A box grows with its lines, so that each has its own place on the side.
  const ends = (id: string) =>
    Math.max(lines.filter((l) => l.source === id).length, lines.filter((l) => l.target === id).length)
  const grids = new Map<string, { members: MapNode[]; columns: number }>()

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
    const result: ElkNode[] = members.filter((n) => !plain(n)).map((node) =>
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
        : { id: node.id, width: BOX.width, height: Math.max(BOX.height, ends(node.id) * LANE) },
    )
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
