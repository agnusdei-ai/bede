import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { PREFETCH_AHEAD } from './speechPieces'
import { RECOVER_AFTER, MAX_AHEAD, ReadAheadGovernor, SLOW_PIECE_MS, SpeechCache } from './speechCache'

const blob = (n: number) => new Blob([new Uint8Array(n)])

describe('the session speech cache', () => {
  it('keeps the most recently used, within a byte and an entry limit', () => {
    const c = new SpeechCache(100, 3)
    c.set('a', blob(40)); c.set('b', blob(40))
    c.get('a')
    c.set('c', blob(40)) // 120 bytes: the least recently used (b) goes
    expect(c.get('b')).toBeNull()
    expect(c.get('a')).not.toBeNull()
    expect(c.byteSize).toBe(80)
    const d = new SpeechCache(1000, 2)
    d.set('1', blob(1)); d.set('2', blob(1)); d.set('3', blob(1))
    expect(d.size).toBe(2)
    expect(d.get('1')).toBeNull()
  })
  it('keeps nothing empty and nothing bigger than the whole cache', () => {
    const c = new SpeechCache(10, 5)
    c.set('empty', blob(0)); c.set('huge', blob(11))
    expect(c.size).toBe(0)
  })
  it('clear() forgets everything', () => {
    const c = new SpeechCache(); c.set('a', blob(5)); c.clear()
    expect(c.size + c.byteSize).toBe(0)
  })
  it('is memory only: the module names no storage', () => {
    const src = readFileSync(join(process.cwd(), 'src/utils/speechCache.ts'), 'utf8')
      .replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '')
    expect(src).not.toMatch(/localStorage|sessionStorage|indexedDB|caches\.|serviceWorker|fetch\(|sendBeacon/)
  })
})

describe('the read-ahead governor', () => {
  it('starts at the full read-ahead the pieces module names', () => {
    expect(MAX_AHEAD).toBe(PREFETCH_AHEAD)
    expect(new ReadAheadGovernor().ahead()).toBe(PREFETCH_AHEAD)
  })
  it('steps down 2, 1, 0 on slow or failed pieces and never below 0', () => {
    const g = new ReadAheadGovernor()
    g.record(SLOW_PIECE_MS + 1, true); expect(g.ahead()).toBe(1)
    g.record(100, false); expect(g.ahead()).toBe(0)
    g.record(100, false); expect(g.ahead()).toBe(0)
  })
  it('a piece exactly at the limit is not slow', () => {
    const g = new ReadAheadGovernor(); g.record(SLOW_PIECE_MS, true)
    expect(g.ahead()).toBe(2)
  })
  it('steps back up one at a time after RECOVER_AFTER quick pieces in a row', () => {
    const g = new ReadAheadGovernor()
    g.record(9999, true); g.record(9999, true); expect(g.ahead()).toBe(0)
    for (let i = 0; i < RECOVER_AFTER - 1; i++) g.record(50, true)
    g.record(9999, true) // a slow one breaks the run
    for (let i = 0; i < RECOVER_AFTER - 1; i++) g.record(50, true)
    expect(g.ahead()).toBe(0)
    g.record(50, true); expect(g.ahead()).toBe(1)
    for (let i = 0; i < RECOVER_AFTER; i++) g.record(50, true)
    expect(g.ahead()).toBe(2)
    for (let i = 0; i < 10; i++) g.record(50, true)
    expect(g.ahead()).toBe(2)
  })
})
