/** The demo asks for a parent's address only when the notes can be emailed
 *  (paused 2026-12-28, docs/DECISIONS.md). */
import { afterEach, expect, it, vi } from 'vitest'
import { isNotesEmailEnabled } from './api'

afterEach(() => vi.unstubAllGlobals())

it.each([
  ['on', () => Promise.resolve(new Response('{"enabled":true}')), true],
  ['paused', () => Promise.resolve(new Response('{"enabled":false}')), false],
  ['an older server', () => Promise.resolve(new Response('', { status: 404 })), false],
  ['unreachable', () => Promise.reject(new Error('offline')), false],
])('%s', async (_name, answer, expected) => {
  vi.stubGlobal('fetch', vi.fn(answer))
  expect(await isNotesEmailEnabled('t')).toBe(expected)
})
