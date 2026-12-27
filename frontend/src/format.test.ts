import { expect, test } from 'vitest'
import type { Route } from './api'
import { bytes, certainty, lineLink, linkLook, listing, pieces, plural, routePath } from './format'

test('numbers and lists read as text', () => {
  expect([plural(1, 'file'), plural(2100, 'file')]).toEqual(['1 file', '2,100 files'])
  expect([bytes(999), bytes(1500), bytes(2_500_000)]).toEqual(['999 B', '1.5 KB', '2.5 MB'])
  expect([listing([]), listing(['a']), listing(['a', 'b'])]).toEqual(['', 'a', 'a and b'])
  expect(listing(['a', 'b', 'c', 'd', 'e'])).toBe('a, b, c, d and e') // not "and 1 more"
  expect(listing(['a', 'b', 'c', 'd', 'e', 'f'])).toBe('a, b, c, d and 2 more')
})

test('code in a sentence is marked', () => {
  expect(pieces('`a` calls `b`')).toEqual([{ code: 'a' }, ' calls ', { code: 'b' }])
})

test('links to lines', () => {
  expect(lineLink('f', 3)).toBe('/files/f#L3')
  expect(lineLink('f', 3, 9)).toBe('/files/f#L3-9')
})

test('a link takes the look of its strongest kind', () => {
  expect(linkLook({ IMPORTS: 5, REQUESTS: 1 })).toBe('REQUESTS')
  expect(linkLook({ IMPORTS: 5, CALLS: 1 })).toBe('code')
  expect(linkLook({ IMPORTS: 5 })).toBe('IMPORTS')
  expect([0.95, 0.8, 0.5].map(certainty)).toEqual(['', 'likely', 'possible'])
})

test('routes show what is known of their path', () => {
  const route = (more: Partial<Route>) => routePath({ prefix: '/api', path: '/notes', full_paths: [], ...more } as Route)
  expect(route({})).toBe('/api/notes')
  expect(route({ path: null })).toBe('/api (path is not a literal)')
  expect(route({ full_paths: [{ path: '/v1/notes', complete: true }, { path: '/notes', complete: false }] as Route['full_paths'] })).toBe('/v1/notes, …/notes')
})
