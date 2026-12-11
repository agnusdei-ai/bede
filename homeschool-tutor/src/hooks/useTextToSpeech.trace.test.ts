/**
 * The owner's real trace, replayed (2026-12-11, Safari, the demo on one CPU).
 *
 * The voice made each piece in 6.7, 7.6, 10.4 and 9.0 seconds, and each piece
 * played for 8.0, 9.4, 14.5 and 9.4 seconds (55,850, 65,759, 101,555 and 65,524
 * bytes of AAC). Synthesis was slower than a piece of speech is short but
 * faster than the speech made, so one piece ahead keeps the voice
 * continuous. A governor that dropped to NO read-ahead after a piece over six
 * seconds asked for the next piece only when the last one ended, and the child
 * heard 9 to 10 seconds of silence between pieces.
 *
 * Driven through the real hook and a stand-in voice that makes one piece at a
 * time on one CPU (a queue), with a fake clock.
 */
import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetVoiceGateForTests, splitForSpeech, useTextToSpeech } from './useTextToSpeech'
import { resetVoiceSpeedForTests } from './useVoiceSpeed'
import { governor } from '../utils/speechCache'

const SYNTH_MS = [6700, 7600, 10400, 9000]
const BYTES = [55850, 65759, 101555, 65524]
const s = (n: number, tail: string) => (`Sentence ${tail} ` + 'tells of the sea and the ships and the sailors, '.repeat(6)).slice(0, n - 1) + '.'
const REPLY = [s(103, 'one'), s(122, 'two'), s(125, 'three'), s(125, 'four')].join(' ')

let requestedAt: number[] = []
let startedAt: number[] = []
let endedAt: number[] = []

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date', 'performance'] })
  localStorage.clear()
  resetVoiceSpeedForTests(); resetVoiceGateForTests()
  requestedAt = []; startedAt = []; endedAt = []
  let serverFreeAt = 0
  vi.stubGlobal('fetch', vi.fn((url: string) => {
    if (String(url).includes('/tutor/voice')) return Promise.resolve({ ok: true, json: async () => ({ configured: true, available: true }) })
    const i = requestedAt.length
    requestedAt.push(Date.now())
    const startsAt = Math.max(Date.now(), serverFreeAt) // one piece at a time
    serverFreeAt = startsAt + SYNTH_MS[i]
    return new Promise((resolve) => setTimeout(() => resolve({
      status: 200, headers: new Headers({ 'X-TTS-Configured': 'True' }),
      blob: async () => new Blob([new Uint8Array(BYTES[i])], { type: 'audio/aac' }),
    }), serverFreeAt - Date.now()))
  }))
  let n = 0
  URL.createObjectURL = vi.fn(() => `blob:${++n}`)
  URL.revokeObjectURL = vi.fn()
  window.HTMLMediaElement.prototype.play = vi.fn(function (this: HTMLAudioElement) {
    if (this.src.startsWith('data:')) return Promise.resolve()
    const i = startedAt.length
    startedAt.push(Date.now())
    setTimeout(() => { endedAt.push(Date.now()); this.onended?.(new Event('ended')) }, (BYTES[i] / 7000) * 1000)
    return Promise.resolve()
  })
  window.HTMLMediaElement.prototype.pause = vi.fn()
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe("the owner's trace: a slow voice that still keeps up with its own audio", () => {
  it('asks for the next piece while one plays, so the silences between pieces stay short', async () => {
    expect(splitForSpeech(REPLY).length).toBe(4)
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak(REPLY) })
    await act(async () => { await vi.advanceTimersByTimeAsync(80_000) })
    expect(startedAt.length).toBe(4)
    expect(endedAt.length).toBe(4)
    for (let i = 1; i < 4; i++) {
      // The silence the child hears between one piece and the next.
      expect(startedAt[i] - endedAt[i - 1], `gap before piece ${i}`).toBeLessThan(1500)
      // Each piece after the first is asked for before the one before it ends.
      expect(requestedAt[i], `piece ${i} requested`).toBeLessThan(endedAt[i - 1] - 1000)
    }
    expect(governor.ahead()).toBeGreaterThanOrEqual(1)
  })
})
