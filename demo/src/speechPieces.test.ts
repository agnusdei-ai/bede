/**
 * The demo speaks a line in the same pieces as the app (owner direction
 * 2026-11-30: the demo and the product both speak in Bede's local voice).
 * Both copies are run here and must agree, and the demo's voice hook is
 * driven to show it asks for the pieces in order, prefetches the next two,
 * and drops the rest on stop().
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as app from '../../homeschool-tutor/src/utils/speechPieces'
import * as demo from './speechPieces'
import { useTextToSpeech } from './useTextToSpeech'

const REPLY = Array.from({ length: 12 }, (_, i) =>
  `Sentence ${i + 1} tells of the sea, the ships, and the patient sailors who crossed it long ago.`).join(' ')

describe('the demo splits a line exactly as the app does', () => {
  it('has the same limits', () => {
    expect(demo.FIRST_PIECE_MAX_CHARS).toBe(app.FIRST_PIECE_MAX_CHARS)
    expect(demo.PIECE_MAX_CHARS).toBe(app.PIECE_MAX_CHARS)
    expect(demo.PREFETCH_AHEAD).toBe(app.PREFETCH_AHEAD)
  })

  it.each(['St.', 'Mr.', 'e.g.', 'J.', 'live.', 'end!', 'why?', '"Here."', 'away.)', '3.5', 'etc.'])(
    'agrees on whether %s ends a sentence', (word) => {
      expect(demo.endsSentence(word)).toBe(app.endsSentence(word))
    })

  it.each([
    REPLY,
    'Good morning. Let us begin.',
    Array.from({ length: 80 }, (_, i) => `word${i}`).join(' '),
    'One, two, three, four, five, six, seven, eight, nine, ten, eleven, twelve, thirteen, fourteen, fifteen, sixteen, seventeen, eighteen, nineteen, twenty, twenty-one, twenty-two, twenty-three, twenty-four, twenty-five.',
    'We visit St. Peter; look closely: this is how I like to live. Music by J. S. Bach, e.g. a minuet, is calm.',
  ])('gives the same pieces: %#', (text) => {
    expect(demo.splitForSpeech(text)).toEqual(app.splitForSpeech(text))
  })

  it('the two files differ only in their opening note', () => {
    const body = (src: string) => src.slice(src.indexOf('/**\n * A line is spoken a piece at a time'))
    const a = readFileSync(resolve(import.meta.dirname, '../../homeschool-tutor/src/utils/speechPieces.ts'), 'utf8')
    const d = readFileSync(resolve(import.meta.dirname, 'speechPieces.ts'), 'utf8')
    expect(body(d)).toBe(body(a))
  })
})

type Req = { text: string; signal: AbortSignal; resolve: () => void }
let requests: Req[] = []
let plays: HTMLAudioElement[] = []

beforeEach(() => {
  requests = []
  plays = []
  vi.stubGlobal('fetch', vi.fn((_url: string, init?: RequestInit) => {
    const text = JSON.parse(String(init?.body)).text as string
    return new Promise((resolve, reject) => {
      init!.signal!.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
      requests.push({
        text, signal: init!.signal!,
        resolve: () => resolve({
          status: 200, headers: new Headers({ 'X-TTS-Configured': 'True' }),
          blob: async () => new Blob([text], { type: 'audio/wav' }),
        }),
      })
    })
  }))
  URL.createObjectURL = vi.fn(() => 'blob:piece')
  URL.revokeObjectURL = vi.fn()
  window.HTMLMediaElement.prototype.play = vi.fn(function (this: HTMLAudioElement) {
    if (!this.src.startsWith('data:')) plays.push(this)
    return Promise.resolve()
  })
  window.HTMLMediaElement.prototype.pause = vi.fn()
})

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe("the demo's voice hook speaks a long line a piece at a time", () => {
  it('asks for the first piece alone, prefetches the next two, and plays every piece', async () => {
    const pieces = demo.splitForSpeech(REPLY)
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { void result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    for (let i = 0; i < pieces.length; i++) {
      await act(async () => { requests[i].resolve() })
      await waitFor(() => expect(plays.length).toBe(i + 1))
      await waitFor(() => expect(requests.length).toBe(Math.min(i + 1 + demo.PREFETCH_AHEAD, pieces.length)))
      act(() => { plays[i].onended?.(new Event('ended')) })
    }
    expect(requests.map((r) => r.text)).toEqual(pieces)
    await waitFor(() => expect(result.current.isSpeaking).toBe(false))
  })

  it('stop() drops the pieces still being fetched', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { void result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(requests.length).toBe(3))
    act(() => { result.current.stop() })
    expect(requests[1].signal.aborted).toBe(true)
    expect(requests[2].signal.aborted).toBe(true)
    await new Promise((r) => setTimeout(r, 30))
    expect(requests.length).toBe(3)
    expect(plays.length).toBe(1)
  })
})

describe('a reply spoken while it streams, in the demo as in the app', () => {
  const STREAMED = 'Good morning, visitor! Let us look at the painting together today, slowly and carefully. '
    + '*leans in* What do you notice first? ' + Array.from({ length: 50 }, (_, i) => `w${i}`).join(' ') + ' done.'

  it.each([1, 4, 9, 33])('both copies cut a streamed reply into the same pieces (chunks of %i)', (size) => {
    const run = (make: () => { push(t: string): string[]; end(): string[] }) => {
      const c = make()
      const out: string[][] = []
      for (let i = 0; i < STREAMED.length; i += size) out.push(c.push(STREAMED.slice(i, i + size)))
      out.push(c.end())
      return out
    }
    expect(run(demo.createSpeechChunker)).toEqual(run(app.createSpeechChunker))
    expect(demo.STREAM_FIRST_MIN_WORDS).toBe(app.STREAM_FIRST_MIN_WORDS)
    expect(demo.STREAM_LONG_SENTENCE_WORDS).toBe(app.STREAM_LONG_SENTENCE_WORDS)
    expect(demo.STREAM_PIECE_MIN_WORDS).toBe(app.STREAM_PIECE_MIN_WORDS)
    expect(demo.STREAM_PIECE_MAX_WORDS).toBe(app.STREAM_PIECE_MAX_WORDS)
  })

  it('asks for the first sentence before the reply ends, prefetches the next, and stop() drops the rest', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const stream = result.current.openSpeechStream()
    act(() => { stream.push('Good morning, visitor! Let us look at the painting together today, ') })
    // A three-word greeting joins the next sentence, so nothing is asked yet.
    await new Promise((r) => setTimeout(r, 20))
    expect(requests.length).toBe(0)
    act(() => { stream.push('slowly and carefully. What do you notice first? The women bend low in the field. ') })
    await waitFor(() => expect(requests.length).toBe(1))
    expect(requests[0].text).toBe('Good morning, visitor! Let us look at the painting together today, slowly and carefully.')
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(plays.length).toBe(1))
    await waitFor(() => expect(requests.length).toBe(2))
    expect(requests[1].text).toBe('What do you notice first? The women bend low in the field.')
    act(() => { result.current.stop() })
    expect(requests[1].signal.aborted).toBe(true)
    act(() => { stream.push('Never spoken. ') })
    act(() => { stream.end() })
    await new Promise((r) => setTimeout(r, 30))
    expect(requests.length).toBe(2)
    expect(plays.length).toBe(1)
    expect(result.current.isSpeaking).toBe(false)
  })

  it('plays every streamed piece, then stops "speaking" once the stream has ended', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const stream = result.current.openSpeechStream()
    act(() => { stream.push('One two three four five six seven, eight nine. Ten. ') })
    act(() => { stream.end() })
    for (let i = 0; i < 2; i++) {
      await waitFor(() => expect(requests.length).toBe(i + 1))
      await act(async () => { requests[i].resolve() })
      await waitFor(() => expect(plays.length).toBe(i + 1))
      act(() => { plays[i].onended?.(new Event('ended')) })
    }
    // A comma is no longer a cut: the sentence is one piece.
    expect(requests.map((r) => r.text)).toEqual(['One two three four five six seven, eight nine.', 'Ten.'])
    await waitFor(() => expect(result.current.isSpeaking).toBe(false))
  })

  it("a new turn's stream ends the last turn's, which can no longer play", async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const first = result.current.openSpeechStream()
    act(() => { first.push('This is the first turn of the lesson today. ') })
    await waitFor(() => expect(requests.length).toBe(1))
    const second = result.current.openSpeechStream()
    expect(requests[0].signal.aborted).toBe(true)
    act(() => { first.push('a late piece. ') })
    act(() => { second.push('This is the second turn of the lesson now. ') })
    await waitFor(() => expect(requests.length).toBe(2))
    expect(requests[1].text).toBe('This is the second turn of the lesson now.')
  })
})
