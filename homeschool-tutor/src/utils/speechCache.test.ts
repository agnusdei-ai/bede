import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { PREFETCH_AHEAD } from './speechPieces'
import { RECOVER_AFTER, RECOVER_FROM_NONE, MAX_AHEAD, ReadAheadGovernor, SLOW_PIECE_MS, SpeechCache, audioSecondsOf } from './speechCache'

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
  it('a failed or silent piece drops it to none, and never below none', () => {
    const g = new ReadAheadGovernor()
    g.record(100, false); expect(g.ahead()).toBe(0)
    g.record(100, false); expect(g.ahead()).toBe(0)
  })
  it('a slow piece alone never drops it below one while synthesis keeps up with playback', () => {
    const g = new ReadAheadGovernor()
    // Owner trace, 2026-12-11: 6.7 s to make 8 s of audio is slow and still keeps up.
    g.record(6700, true, 8); expect(g.ahead()).toBe(2) // not slower than the audio: no change
    g.record(10400, true, 7); expect(g.ahead()).toBe(1) // slower than the audio it made: one ahead
    for (let i = 0; i < 20; i++) g.record(9000, true, 9.4) // slow but keeping up, again and again
    expect(g.ahead()).toBe(1)
  })
  it('a piece slower than the audio it made steps two down to one', () => {
    const g = new ReadAheadGovernor()
    g.record(12000, true, 9); expect(g.ahead()).toBe(1)
  })
  it('comes back from none after RECOVER_FROM_NONE ok pieces, and to two only when clearly faster', () => {
    const g = new ReadAheadGovernor()
    g.record(50, false)
    for (let i = 0; i < RECOVER_FROM_NONE - 1; i++) g.record(8000, true, 9)
    expect(g.ahead()).toBe(0)
    g.record(8000, true, 9); expect(g.ahead()).toBe(1)
    for (let i = 0; i < 30; i++) g.record(8000, true, 9) // keeping up but not clearly faster
    expect(g.ahead()).toBe(1)
    for (let i = 0; i < RECOVER_AFTER - 1; i++) g.record(3000, true, 9) // clearly faster
    expect(g.ahead()).toBe(1)
    g.record(3000, true, 9); expect(g.ahead()).toBe(2)
  })
  it('a piece that is not clearly faster breaks the run toward two', () => {
    const g = new ReadAheadGovernor()
    g.record(12000, true, 9) // down to one
    g.record(3000, true, 9); g.record(3000, true, 9)
    g.record(8000, true, 9) // keeping up, not clearly faster: the run starts over
    g.record(3000, true, 9); g.record(3000, true, 9)
    expect(g.ahead()).toBe(1)
    g.record(3000, true, 9); expect(g.ahead()).toBe(2)
  })
  it('with no audio length known, the old absolute limit decides', () => {
    const g = new ReadAheadGovernor()
    g.record(SLOW_PIECE_MS + 1, true); expect(g.ahead()).toBe(1)
    g.record(SLOW_PIECE_MS + 1, true); expect(g.ahead()).toBe(1)
  })
  it('estimates audio length from bytes: AAC 7000 a second, WAV 48000', () => {
    expect(audioSecondsOf({ size: 55850, type: 'audio/aac' })).toBeCloseTo(7.98, 1)
    expect(audioSecondsOf({ size: 96000, type: 'audio/wav' })).toBe(2)
  })
})
