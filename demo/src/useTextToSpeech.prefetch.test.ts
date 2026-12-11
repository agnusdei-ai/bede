/**
 * The demo's voice keeps two pieces ahead, as the app's does, and nothing
 * stale ever plays (owner direction 2026-12-02; mirrors
 * homeschool-tutor/src/hooks/useTextToSpeech.prefetch.test.ts). Every piece
 * ahead belongs to the line it was asked for: a new line, stop(), a barge-in
 * or leaving the screen drops them all, and one that answers late never
 * plays. The timing lines carry numbers, never words.
 */
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { clearSpeechCache } from './speechCache'
import { clearDebugEntries, getDebugEntries } from './debugBus'
import { PREFETCH_AHEAD, splitForSpeech } from './speechPieces'
import { useTextToSpeech } from './useTextToSpeech'

const REPLY = Array.from({ length: 10 }, (_, i) =>
  `Sentence number ${i + 1} tells the story of the sea, the ships, and the patient sailors who crossed it long ago.`).join(' ')

type Req = { text: string; signal: AbortSignal; resolve: () => void; fail: () => void; aheadAtAsk: number }
let requests: Req[] = []
let plays: { src: string; el: HTMLAudioElement }[] = []
let created: string[] = []
let revoked: string[] = []

beforeEach(() => {
  clearDebugEntries()
  requests = []
  plays = []
  created = []
  revoked = []
  vi.stubGlobal('fetch', vi.fn((_url: string, init?: RequestInit) => {
    const text = JSON.parse(String(init?.body)).text as string
    return new Promise((resolve, reject) => {
      const signal = init!.signal!
      signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
      requests.push({
        text, signal, aheadAtAsk: requests.length - plays.length,
        fail: () => reject(new TypeError('Load failed')),
        resolve: () => resolve({
          status: 200, headers: new Headers({ 'X-TTS-Configured': 'True' }),
          blob: async () => new Blob([text], { type: 'audio/aac' }),
        }),
      })
    })
  }))
  let n = 0
  URL.createObjectURL = vi.fn((b: Blob) => { const u = `blob:${++n}:${(b as Blob).size}`; created.push(u); return u })
  URL.revokeObjectURL = vi.fn((u: string) => { revoked.push(u) })
  window.HTMLMediaElement.prototype.play = vi.fn(function (this: HTMLAudioElement) {
    if (!this.src.startsWith('data:')) plays.push({ src: this.src, el: this })
    return Promise.resolve()
  })
  window.HTMLMediaElement.prototype.pause = vi.fn()
})

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

const endCurrent = () => act(() => { plays[plays.length - 1].el.onended?.(new Event('ended')) })
const settle = () => new Promise((r) => setTimeout(r, 30))
const bytesPlayed = (i: number) => Number(plays[i].src.split(':')[2])

describe("the demo's voice keeps two pieces ahead", () => {
  it('never more than PREFETCH_AHEAD beyond the piece about to play', async () => {
    const pieces = splitForSpeech(REPLY)
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { void result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    for (let i = 0; i < pieces.length; i++) {
      await act(async () => { for (const r of requests) r.resolve() })
      await waitFor(() => expect(plays.length).toBe(i + 1))
      await waitFor(() => expect(requests.length).toBe(Math.min(i + 1 + PREFETCH_AHEAD, pieces.length)))
      endCurrent()
    }
    for (const r of requests) expect(r.aheadAtAsk).toBeLessThanOrEqual(PREFETCH_AHEAD)
    expect(requests.map((r) => r.text)).toEqual(pieces)
    await waitFor(() => expect(result.current.isSpeaking).toBe(false))
    expect([...revoked].sort()).toEqual([...created].sort())
  })

  it('plays in order when a later piece answers first, and skips one that fails', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { void result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(requests.length).toBe(3))
    await act(async () => { requests[2].resolve() })
    endCurrent()
    await settle()
    expect(plays.length).toBe(1)
    await act(async () => { requests[1].fail() })
    await waitFor(() => expect(plays.length).toBe(2))
    expect(bytesPlayed(1)).toBe(requests[2].text.length)
    // After a failed piece the voice asks for the rest one at a time; end the line
    // here so nothing is left asking while the next test runs.
    act(() => { result.current.stop() })
  })

  it('a new line while two pieces sit downloaded: neither plays, nor is its audio opened', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { void result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(requests.length).toBe(3))
    await act(async () => { requests[1].resolve(); requests[2].resolve() })
    await settle()
    act(() => { void result.current.speak('A new line begins here.') })
    await waitFor(() => expect(requests.length).toBe(4))
    await act(async () => { requests[3].resolve() })
    await waitFor(() => expect(plays.length).toBe(2))
    expect(bytesPlayed(1)).toBe('A new line begins here.'.length)
    expect(created.length).toBe(2)
  })

  it('a request that answers after the next line started never plays', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { void result.current.speak('First line, first piece. ' + REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    act(() => { void result.current.speak('The second line.') })
    await waitFor(() => expect(requests.length).toBe(2))
    expect(requests[0].signal.aborted).toBe(true)
    await act(async () => { requests[0].resolve() })
    await settle()
    expect(plays.length).toBe(0)
    await act(async () => { requests[1].resolve() })
    await waitFor(() => expect(plays.length).toBe(1))
    expect(bytesPlayed(0)).toBe('The second line.'.length)
  })

  it('stop() and leaving the screen drop both pieces ahead', async () => {
    for (const end of ['stop', 'unmount'] as const) {
      requests = []
      plays = []
      clearSpeechCache() // the first round's piece is kept; this round asks again
      const { result, unmount } = renderHook(() => useTextToSpeech('sample-token'))
      act(() => { void result.current.speak(REPLY) })
      await waitFor(() => expect(requests.length).toBe(1))
      await act(async () => { requests[0].resolve() })
      await waitFor(() => expect(requests.length).toBe(3))
      if (end === 'stop') act(() => { result.current.stop() })
      else unmount()
      expect(requests.slice(1).every((r) => r.signal.aborted)).toBe(true)
      await settle()
      expect(requests.length).toBe(3)
      expect(plays.length).toBe(1)
      if (end === 'stop') unmount()
    }
  })

  it('the timing lines never carry a word of the reply', async () => {
    const secret = 'Zanzibar marmalade is the password for the lighthouse keeper.'
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const stream = result.current.openSpeechStream()
    act(() => { stream.push(`${secret} ${REPLY} `) })
    act(() => { stream.end() })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(plays.length).toBe(1))
    endCurrent()
    await act(async () => { requests[1].resolve() })
    await waitFor(() => expect(plays.length).toBe(2))
    const lines = getDebugEntries().map((e) => e.message)
    const timing = lines.filter((l) => l.startsWith('TTS piece fetched') || l.startsWith('TTS backend playback STARTED'))
    expect(timing.some((l) => /^TTS piece fetched gen=\d+ idx=0 chars=\d+ ms=\d+ bytes=\d+ ok$/.test(l))).toBe(true)
    expect(timing.some((l) => /idx=1 gap_ms=\d+ ahead=\d$/.test(l))).toBe(true)
    for (const l of timing) {
      for (const w of ['Zanzibar', 'marmalade', 'lighthouse', 'Sentence', 'sailors']) expect(l).not.toContain(w)
    }
  })
})
