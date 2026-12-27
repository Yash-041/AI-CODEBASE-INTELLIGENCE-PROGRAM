import { expect, test, vi } from 'vitest'
import type { Architecture, MapEdge, MapNode } from './api'
import { draw, filter, findPath, labelSpot, roundedPath } from './mapLayout'

vi.mock('elkjs/lib/elk-api', () => ({ default: class {} })) // it needs a web worker
vi.mock('elkjs/lib/elk-worker.min.js?worker', () => ({ default: class {} }))

const node = (id: string, more: Partial<MapNode> = {}): MapNode => ({
  id, parent: null, kind: 'layer', label: id, path: id, layer: null, files: 1, lines: 1, symbols: 1, routes: 0,
  confidence: 1, can_open: false, open: false, ...more,
})
const edge = (source: string, target: string, types: Record<string, number> = { CALLS: 1 }, sure = 1): MapEdge => ({
  source, target, types, confidence: Object.fromEntries(Object.keys(types).map((t) => [t, sure])),
})
const map = (nodes: MapNode[], edges: MapEdge[]): Architecture => ({ nodes, edges, layers: {}, files_on_map: 0, files_scanned: 0, focus: null })
const ids = (nodes: MapNode[]) => nodes.map((n) => n.id)

test('hiding a layer takes its links and empty frames along', () => {
  const data = map(
    [node('app', { open: true }), node('inner', { parent: 'app', open: true }), node('spec', { parent: 'inner', layer: 'tests' }), node('api', { layer: 'backend' })],
    [edge('spec', 'api')],
  )
  const left = filter(data, new Set(['tests']))
  expect(ids(left.nodes)).toEqual(['api'])
  expect(left.edges).toEqual([])
  expect(ids(filter(data, new Set()).nodes)).toHaveLength(4)
})

test('a link goes when none of its kinds is left', () => {
  const data = map([node('a'), node('b')], [edge('a', 'b', { CALLS: 2, IMPORTS: 1 }, 0.8)])
  expect(filter(data, new Set(), new Set(['CALLS'])).edges[0].types).toEqual({ IMPORTS: 1 })
  expect(filter(data, new Set(), new Set(['CALLS', 'IMPORTS'])).edges).toEqual([])
  expect(filter(data, new Set(), new Set(), 0.9).edges).toEqual([])
})

test('the shortest path follows the arrows', () => {
  const edges = [edge('a', 'b'), edge('b', 'c'), edge('c', 'd'), edge('a', 'c'), edge('c', 'a')]
  expect(findPath(edges, 'a', 'd')).toEqual(['a', 'c', 'd'])
  expect(findPath(edges, 'd', 'a')).toBeNull()
})

test('two boxes that need each other share one arrow, in the order of the layers', () => {
  const nodes = [node('page', { layer: 'frontend' }), node('api', { layer: 'backend' })]
  const [line, ...others] = draw(nodes, [edge('api', 'page'), edge('page', 'api')])
  expect(others).toEqual([])
  expect(line).toMatchObject({ source: 'page', target: 'api', twoWay: true, forward: true })
  // A request keeps its own arrow, because it has its own look.
  expect(draw(nodes, [edge('api', 'page'), edge('page', 'api', { REQUESTS: 1 })])).toHaveLength(2)
})

test('lines that meet at a box differ in colour', () => {
  const nodes = ['hub', 'a', 'b', 'c', 'd'].map((id) => node(id))
  const lines = draw(nodes, ['a', 'b', 'c', 'd'].map((id) => edge('hub', id)))
  expect(new Set(lines.map((l) => l.hue)).size).toBe(4)
})

test('corners are rounded, and labels sit in the middle', () => {
  const points = [{ x: 0, y: 0 }, { x: 100, y: 0 }, { x: 100, y: 50 }]
  expect(roundedPath(points)).toBe('M 0 0 L 90 0 Q 100 0 100 10 L 100 50')
  expect(labelSpot({ points: points.slice(0, 2) })).toEqual({ x: 50, y: 0 })
})
