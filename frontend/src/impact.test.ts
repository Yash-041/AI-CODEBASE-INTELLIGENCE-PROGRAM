import { expect, test } from 'vitest'
import type { Impact, ImpactNode } from './api'
import { impactGraph, impactSummary, trail } from './impact'

const place = (id: string, distance: number, through: string, more: Partial<ImpactNode> = {}): ImpactNode => ({
  id, kind: 'function', name: id, file_id: `file of ${id}`, path: `src/${id}.py`, start_line: 1, end_line: 2,
  distance, through, certain: true, confidence: 1, type: 'CALLS', line: 1, test: false, ...more,
})
const impact = (nodes: ImpactNode[], unlinked = 0): Impact => ({
  node: { id: 'save', kind: 'function', name: 'save', file_id: 'f', path: 'src/save.py', start_line: 1, end_line: 2 },
  nodes, truncated: false, unlinked_total: unlinked, unlinked: [],
})

test('the way to a place goes through its callers', () => {
  const nodes = [place('create', 1, 'save'), place('post', 2, 'create'), place('other', 1, 'save')]
  expect(trail(nodes, 'post').map((n) => n.id)).toEqual(['create', 'post'])
  expect(trail([place('a', 1, 'b'), place('b', 1, 'a')], 'a')).toHaveLength(2) // a circle ends
})

test('the summary counts only what was found', () => {
  expect(impactSummary(impact([], 2), [])[1]).toContain('2 calls with the same name could not be linked')
  const nodes = [place('create', 1, 'save'), place('test_it', 2, 'create', { test: true }), place('page', 2, 'create', { certain: false })]
  const text = impactSummary(impact(nodes), nodes).join(' ')
  expect(text).toContain('Changing save reaches 3 places in 3 files.')
  expect(text).toContain('1 place uses it directly, and 2 more are reached through it.')
  expect(text).toContain('1 test reaches it, so run that first.')
  expect(text).toContain('1 of them are only possible')
})

test('a column of the graph is cut, and says by how much', () => {
  const nodes = Array.from({ length: 20 }, (_, i) => place(`n${i}`, 1, 'save'))
  const { steps, wires } = impactGraph(impact(nodes), nodes, false)
  expect(steps.find((s) => s.kind === 'more')?.name).toBe('8 more')
  expect(wires).toHaveLength(12)
  // In one file they become one box.
  const same = nodes.map((n) => ({ ...n, file_id: 'one' }))
  expect(impactGraph(impact(same), same, true).steps).toHaveLength(2)
})
