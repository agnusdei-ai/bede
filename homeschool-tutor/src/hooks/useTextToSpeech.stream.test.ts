/**
 * Bede speaks a reply WHILE it streams (owner direction 2026-11-30): the
 * first piece is the reply's first clause, later pieces end at sentences,
 * each piece is fetched while the one before it plays, and everything the
 * whole-line path guarantees still holds: the child's speed with pitch kept,
 * markers and stage directions never spoken, stop() (a barge-in, a new turn,
 * muting) drops the queue and every later push, and one turn's speech never
 * mixes with the next turn's.
 */
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  STREAM_FIRST_MAX_WORDS, STREAM_FIRST_MIN_WORDS, STREAM_PIECE_MAX_WORDS, createSpeechChunker,
} from '../utils/speechPieces'
import { resetVoiceGateForTests, useTextToSpeech } from './useTextToSpeech'
import { resetVoiceSpeedForTests } from './useVoiceSpeed'

const words = (s: string) => s.split(/\s+/).filter(Boolean)

/** Feeds `text` to a chunker in small, uneven chunks, as a stream does. */
function streamed(text: string, size = 7): { live: string[][]; all: string[] } {
  const c = createSpeechChunker()
  const live: string[][] = []
  for (let i = 0; i < text.length; i += size) live.push(c.push(text.slice(i, i + size)))
  const all = [...live.flat(), ...c.end()]
  return { live, all }
}

const REPLY = 'Good morning, Ada! Let us look at the painting together today, slowly and carefully. '
  + 'What do you notice first? The three women bend low in the golden field. '
  + Array.from({ length: 60 }, (_, i) => `word${i}`).join(' ') + ' and then we rest.'

describe('createSpeechChunker', () => {
  it('keeps every word, in order', () => {
    expect(words(streamed(REPLY).all.join(' '))).toEqual(words(REPLY))
    expect(words(streamed(REPLY, 1).all.join(' '))).toEqual(words(REPLY))
  })

  it('makes the first piece the first clause: at least six words ending at a break', () => {
    const first = streamed(REPLY).all[0]
    // "Good morning, Ada!" is only three words, so it runs on to the next break.
    expect(first).toBe('Good morning, Ada! Let us look at the painting together today,')
    expect(words(first).length).toBeGreaterThanOrEqual(STREAM_FIRST_MIN_WORDS)
  })

  it('cuts the first piece at twelve words when no break comes', () => {
    const text = Array.from({ length: 30 }, (_, i) => `w${i}`).join(' ')
    expect(words(streamed(text).all[0])).toHaveLength(STREAM_FIRST_MAX_WORDS)
  })

  it('ends later pieces at a sentence, or at about forty words', () => {
    const pieces = streamed(REPLY).all
    expect(pieces[1]).toBe('slowly and carefully.')
    expect(pieces[2]).toBe('What do you notice first?')
    for (const p of pieces.slice(1)) expect(words(p).length).toBeLessThanOrEqual(STREAM_PIECE_MAX_WORDS)
  })

  it('hands a piece over as soon as it is complete, before the stream ends', () => {
    const { live } = streamed(REPLY)
    const firstReady = live.findIndex((p) => p.length > 0)
    expect(firstReady).toBeGreaterThanOrEqual(0)
    expect(firstReady * 7).toBeLessThan(80) // within the first clause's characters
  })

  it('never cuts inside a stage direction, so it is dropped whole', () => {
    // The direction holds its own full stops, where a piece would otherwise end.
    const text = 'Here is the picture we will study this morning. *Bede smiles. He points.* Look closely here. '
    const { all } = streamed(text, 3)
    expect(all.some((p) => p.includes('*Bede smiles. He points.*'))).toBe(true)
    for (const p of all) expect((p.match(/\*/g) ?? []).length % 2).toBe(0)
  })

  it('does not split a number or a word still arriving', () => {
    const c = createSpeechChunker()
    expect(c.push('The answer to the question is 3.')).toEqual([])
    expect(c.push('5 metres long, which is quite far.')).toEqual(['The answer to the question is 3.5 metres long,'])
  })
})

type Req = { text: string; signal: AbortSignal; resolve: () => void }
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
        text, signal,
        resolve: () => resolve({
          status: 200,
          headers: new Headers({ 'X-TTS-Configured': 'True' }),
          blob: async () => new Blob([text], { type: 'audio/aac' }),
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

describe('a reply spoken while it streams', () => {
  it('asks for the first clause while the reply is still streaming, prefetches the next, and plays them all at the chosen speed', async () => {
    localStorage.setItem('bede-voice-speed', 'faster')
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const stream = result.current.openSpeechStream()
    act(() => { stream.push('✨ Good morning, Ada! Let us look at the painting together today, ') })
    // The stream has not ended, and the first clause is already asked for,
    // without its marker.
    await waitFor(() => expect(requests.length).toBe(1))
    expect(requests[0].text).toBe('Good morning, Ada! Let us look at the painting together today,')
    expect(result.current.isSpeaking).toBe(true)
    act(() => { stream.push('slowly and carefully. *nods* What do you notice first? ') })
    // Not fetched ahead until the first piece plays.
    await new Promise((r) => setTimeout(r, 20))
    expect(requests.length).toBe(1)
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(plays.length).toBe(1))
    await waitFor(() => expect(requests.length).toBe(2))
    expect(requests[1].text).toBe('slowly and carefully.')
    act(() => { stream.end() })
    endCurrent()
    await act(async () => { requests[1].resolve() })
    await waitFor(() => expect(plays.length).toBe(2))
    await waitFor(() => expect(requests.length).toBe(3))
    expect(requests[2].text).toBe('What do you notice first?')
    endCurrent()
    await act(async () => { requests[2].resolve() })
    await waitFor(() => expect(plays.length).toBe(3))
    endCurrent()
    await waitFor(() => expect(result.current.isSpeaking).toBe(false))
    for (const p of plays) expect([p.rate, p.pitch]).toEqual([1.5, true])
  })

  it('stays "speaking" between pieces while the reply is still streaming', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const stream = result.current.openSpeechStream()
    act(() => { stream.push('One two three four five six seven, ') })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(plays.length).toBe(1))
    endCurrent()
    await new Promise((r) => setTimeout(r, 20))
    expect(result.current.isSpeaking).toBe(true)
    act(() => { stream.end() })
    await waitFor(() => expect(result.current.isSpeaking).toBe(false))
  })

  it('stop() (a barge-in) drops what is queued and everything pushed afterwards', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const stream = result.current.openSpeechStream()
    act(() => { stream.push('Good morning, Ada! Let us look at the painting together today, slowly. More. ') })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(plays.length).toBe(1))
    await waitFor(() => expect(requests.length).toBe(2))
    act(() => { result.current.stop() })
    expect(requests[1].signal.aborted).toBe(true)
    act(() => { stream.push('And this sentence must never be spoken. ') })
    act(() => { stream.end() })
    await new Promise((r) => setTimeout(r, 30))
    expect(requests.length).toBe(2)
    expect(plays.length).toBe(1)
    expect(result.current.isSpeaking).toBe(false)
  })

  it("one turn's speech never mixes with the next turn's", async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const first = result.current.openSpeechStream()
    act(() => { first.push('This is the first turn of the lesson today, ') })
    await waitFor(() => expect(requests.length).toBe(1))
    // The next turn starts: the turn's own stopSpeech(), then its stream.
    act(() => { result.current.stop() })
    const second = result.current.openSpeechStream()
    act(() => { first.push('a late piece of the first turn. ') })
    act(() => { first.end() })
    act(() => { second.push('This is the second turn of the lesson now, ') })
    await waitFor(() => expect(requests.length).toBe(2))
    expect(requests[1].text).toBe('This is the second turn of the lesson now,')
    // The first turn's request coming back late cannot play.
    await act(async () => { requests[0].resolve() })
    await new Promise((r) => setTimeout(r, 20))
    expect(plays.length).toBe(0)
    await act(async () => { requests[1].resolve() })
    await waitFor(() => expect(plays.length).toBe(1))
    expect(requests.map((r) => r.text).some((t) => t.includes('late piece'))).toBe(false)
  })

  it('says nothing with speech switched off (muted)', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token', false))
    const stream = result.current.openSpeechStream()
    act(() => { stream.push('Good morning, Ada! Let us look at the painting together today. ') })
    act(() => { stream.end() })
    await new Promise((r) => setTimeout(r, 20))
    expect(requests.length).toBe(0)
    expect(result.current.isSpeaking).toBe(false)
  })

  it('muting mid-reply stops it and nothing more is spoken', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const stream = result.current.openSpeechStream()
    act(() => { stream.push('Good morning, Ada! Let us look at the painting together today, ') })
    await waitFor(() => expect(requests.length).toBe(1))
    act(() => { result.current.toggle() })
    act(() => { stream.push('and more words that come after muting. ') })
    act(() => { stream.end() })
    await act(async () => { requests[0].resolve() })
    await new Promise((r) => setTimeout(r, 20))
    expect(plays.length).toBe(0)
    expect(requests.length).toBe(1)
  })
})
