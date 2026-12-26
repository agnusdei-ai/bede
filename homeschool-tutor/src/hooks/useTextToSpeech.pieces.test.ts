/**
 * A long line is spoken a piece at a time (docs/DECISIONS.md entry 46,
 * owner ruling 2026-11-30): Bede's local voice takes a few seconds per
 * sentence, so a whole reply asked for at once ran past
 * SPEAK_REQUEST_TIMEOUT_MS and was silent. Each piece is requested in order,
 * the next pieces (at most PREFETCH_AHEAD) fetched while the current one plays, every piece plays at the
 * child's speed with pitch kept, and stop() drops the rest.
 */
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  FIRST_PIECE_MAX_CHARS, PIECE_MAX_CHARS, PREFETCH_AHEAD, resetVoiceGateForTests, splitForSpeech, useTextToSpeech,
} from './useTextToSpeech'
import { resetVoiceSpeedForTests } from './useVoiceSpeed'

const REPLY = Array.from({ length: 14 }, (_, i) =>
  `Sentence number ${i + 1} tells the story of the sea, the ships, and the patient sailors who crossed it long ago.`).join(' ')

type Req = { text: string; signal: AbortSignal; resolve: () => void; fail: () => void }
let requests: Req[] = []
let plays: { src: string; rate: number; pitch: unknown; el: HTMLAudioElement }[] = []

beforeEach(() => {
  localStorage.clear()
  resetVoiceSpeedForTests()
  resetVoiceGateForTests()
  requests = []
  plays = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (String(url).includes('/tutor/voice')) {
      return Promise.resolve({ ok: true, json: async () => ({ configured: true, where: 'local', available: true }) })
    }
    const text = JSON.parse(String(init?.body)).text as string
    return new Promise((resolve, reject) => {
      const signal = init!.signal!
      signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
      requests.push({
        text, signal, fail: () => reject(new TypeError("Load failed")),
        resolve: () => resolve({
          status: 200,
          headers: new Headers({ 'X-TTS-Configured': 'True' }),
          blob: async () => new Blob([text], { type: 'audio/wav' }),
        }),
      })
    })
  }))
  let n = 0
  URL.createObjectURL = vi.fn(() => `blob:piece-${++n}`)
  URL.revokeObjectURL = vi.fn()
  window.HTMLMediaElement.prototype.play = vi.fn(function (this: HTMLAudioElement) {
    const el = this as HTMLAudioElement
    if (!el.src.startsWith('data:')) plays.push({ src: el.src, rate: el.playbackRate, pitch: el.preservesPitch, el })
    return Promise.resolve()
  })
  window.HTMLMediaElement.prototype.pause = vi.fn()
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  localStorage.clear()
})

const endCurrent = () => act(() => { plays[plays.length - 1].el.onended?.(new Event('ended')) })

describe('splitForSpeech', () => {
  it('keeps every word, in order, and no piece over its limit', () => {
    const pieces = splitForSpeech(REPLY)
    expect(pieces.join(' ').split(/\s+/)).toEqual(REPLY.split(/\s+/))
    expect(pieces[0].length).toBeLessThanOrEqual(FIRST_PIECE_MAX_CHARS)
    for (const p of pieces) expect(p.length).toBeLessThanOrEqual(PIECE_MAX_CHARS)
    // Every piece ends at a sentence end: no sentence is split.
    for (const p of pieces) expect(p.endsWith('.')).toBe(true)
    expect(pieces.length).toBeGreaterThan(5)
  })

  it('splits a sentence too long for one piece at a comma or space, never mid-word', () => {
    const long = Array.from({ length: 60 }, (_, i) => `word${i}`).join(' ')
    const pieces = splitForSpeech(long)
    expect(pieces.join(' ')).toBe(long)
    for (const p of pieces) expect(long.split(' ')).toEqual(expect.arrayContaining(p.split(' ')))
  })

  it('leaves a short line whole: one request, as before', () => {
    expect(splitForSpeech('Good morning. Let us begin.')).toEqual(['Good morning. Let us begin.'])
  })

  it('keeps a sentence whole across a semicolon, a colon or an abbreviation', () => {
    const line = 'We will visit St. Peter; look closely: this is how I like to live. ' + 'Next comes a much longer sentence. '.repeat(4)
    const pieces = splitForSpeech(line)
    expect(pieces[0].startsWith('We will visit St. Peter; look closely: this is how I like to live.')).toBe(true)
    for (const p of pieces) expect(p.endsWith('.')).toBe(true)
  })

  it('keeps a first sentence longer than the first-piece limit whole, up to the piece limit', () => {
    const sentence = 'This sentence runs on for a while, with a comma or two, so that it is longer than the first limit of the line, yet still fine.'
    expect(sentence.length).toBeGreaterThan(FIRST_PIECE_MAX_CHARS)
    expect(sentence.length).toBeLessThanOrEqual(PIECE_MAX_CHARS)
    expect(splitForSpeech(`${sentence} And then more.`)[0]).toBe(sentence)
  })
})

describe('a long reply is spoken a piece at a time', () => {
  it('asks for the first piece alone, prefetches the next while one plays, and plays them back to back', async () => {
    localStorage.setItem('bede-voice-speed', 'slow')
    const pieces = splitForSpeech(REPLY)
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    expect(requests[0].text).toBe(pieces[0])
    for (let i = 0; i < pieces.length; i++) {
      await act(async () => { requests[i].resolve() })
      await waitFor(() => expect(plays.length).toBe(i + 1))
      // The next pieces (two at most) are already being fetched while this one plays.
      await waitFor(() => expect(requests.length).toBe(Math.min(i + 1 + PREFETCH_AHEAD, pieces.length)))
      expect(plays[i].rate).toBe(0.5)
      expect(plays[i].pitch).toBe(true)
      expect(result.current.isSpeaking).toBe(true)
      endCurrent()
    }
    expect(requests.map((r) => r.text)).toEqual(pieces)
    await waitFor(() => expect(result.current.isSpeaking).toBe(false))
  })

  it('a piece that fails is skipped and the rest of the reply goes on', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(plays.length).toBe(1))
    await waitFor(() => expect(requests.length).toBe(3))
    endCurrent()
    // The second piece's request fails (as a timeout or dropped connection
    // does): it is silent, and the third piece still plays next, in order.
    await act(async () => { requests[1].fail() })
    await act(async () => { requests[2].resolve() })
    await waitFor(() => expect(plays.length).toBe(2))
    expect(plays[1].src).toBe('blob:piece-2')
    // After a failed piece the voice asks for the rest one at a time
    // (utils/speechCache.ts's governor): three pieces asked for so far, and
    // no fourth while the third plays.
    await new Promise((r) => setTimeout(r, 30))
    expect(requests.length).toBe(3)
    expect(result.current.isSpeaking).toBe(true)
  })

  it('stop() ends the reply and drops the pieces still being fetched', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(plays.length).toBe(1))
    await waitFor(() => expect(requests.length).toBe(3))
    act(() => { result.current.stop() })
    expect(requests[1].signal.aborted).toBe(true)
    expect(requests[2].signal.aborted).toBe(true)
    expect(result.current.isSpeaking).toBe(false)
    // Nothing further is requested or played for that reply.
    await new Promise((r) => setTimeout(r, 30))
    expect(requests.length).toBe(3)
    expect(plays.length).toBe(1)
  })
})
