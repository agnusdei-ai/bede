/**
 * Bede speaks a reply WHILE it streams (owner direction 2026-11-30): the
 * first piece is the reply's first whole sentence, later pieces are whole
 * sentences joined up (owner direction 2026-12-02: a sentence is never split
 * across two clips unless it is too long for one), the next pieces (at most
 * PREFETCH_AHEAD) are fetched while one plays, and everything the
 * whole-line path guarantees still holds: the child's speed with pitch kept,
 * markers and stage directions never spoken, stop() (a barge-in, a new turn,
 * muting) drops the queue and every later push, and one turn's speech never
 * mixes with the next turn's.
 */
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  STREAM_FIRST_MIN_WORDS, STREAM_LONG_SENTENCE_WORDS, STREAM_PIECE_MAX_WORDS, STREAM_PIECE_MIN_WORDS,
  createSpeechChunker, endsSentence,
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

  it('makes the first piece whole sentences, never a clause of one', () => {
    // "Good morning, Ada!" is three words, under STREAM_FIRST_MIN_WORDS, so the
    // next sentence joins it: a one-second greeting would end before the next
    // piece arrives on a slow connection.
    expect(streamed(REPLY).all[0]).toBe('Good morning, Ada! Let us look at the painting together today, slowly and carefully.')
    // A comma after six words is no longer a cut: the sentence stays whole.
    expect(streamed('This is how I like to live, Ada, every single day. More.', 3).all[0])
      .toBe('This is how I like to live, Ada, every single day.')
  })

  it('cuts only a genuinely long first sentence, at its latest clause break', () => {
    const text = Array.from({ length: 40 }, (_, i) => `w${i}${i === 8 || i === 20 ? ',' : ''}`).join(' ') + '. '
    const first = streamed(text).all[0]
    expect(first.endsWith('w20,')).toBe(true)
    expect(words(first).length).toBeLessThan(STREAM_LONG_SENTENCE_WORDS)
    // With no clause break at all it is cut at a word, never inside one.
    const bare = Array.from({ length: 40 }, (_, i) => `w${i}`).join(' ') + '. '
    expect(words(streamed(bare).all[0])).toHaveLength(STREAM_LONG_SENTENCE_WORDS)
    expect(STREAM_FIRST_MIN_WORDS).toBeLessThan(STREAM_LONG_SENTENCE_WORDS)
  })

  it('joins later sentences until a piece has enough words, and never passes about forty', () => {
    const pieces = streamed(REPLY).all
    expect(pieces[1]).toBe('What do you notice first? The three women bend low in the golden field.')
    expect(words(pieces[1]).length).toBeGreaterThanOrEqual(STREAM_PIECE_MIN_WORDS)
    // A run of forty words with no stop is cut at forty, at a word.
    expect(words(pieces[2])).toHaveLength(STREAM_PIECE_MAX_WORDS)
    for (const p of pieces.slice(1)) expect(words(p).length).toBeLessThanOrEqual(STREAM_PIECE_MAX_WORDS)
  })

  it.each([
    // Each abbreviation comes after six words, where a wrong full stop would cut.
    ['St. Joseph', 'On Sunday we read the story of St. Joseph together. Then we rest.', 'On Sunday we read the story of St. Joseph together.'],
    ['an initial', 'We listened to calm music written by J. S. Bach today. Then we rest.', 'We listened to calm music written by J. S. Bach today.'],
    ['e.g.', 'We looked at many small animals, e.g. mice, today. Then we rest.', 'We looked at many small animals, e.g. mice, today.'],
    ['a closing quote', 'He said to the class, "Look over here." Then we rest.', 'He said to the class, "Look over here."'],
  ])('does not end a sentence at %s', (_name, text, first) => {
    expect(streamed(text, 2).all[0]).toBe(first)
  })

  it('hands a piece over as soon as it is complete, before the stream ends', () => {
    const { live } = streamed(REPLY)
    const firstReady = live.findIndex((p) => p.length > 0)
    expect(firstReady).toBeGreaterThanOrEqual(0)
    expect(firstReady * 7).toBeLessThan(100) // within the first piece's characters (86) and the space after
  })

  it('never cuts inside a stage direction, so it is dropped whole', () => {
    // The direction holds its own full stops, where a piece would otherwise end.
    const text = 'Here is the picture we will study this morning. *Bede smiles. He points.* Look closely here. '
    const { all } = streamed(text, 3)
    expect(all.some((p) => p.includes('*Bede smiles. He points.*'))).toBe(true)
    for (const p of all) expect((p.match(/\*/g) ?? []).length % 2).toBe(0)
  })

  it('knows a sentence end from an abbreviation or an initial', () => {
    for (const w of ['live.', 'done!', 'why?', '"Here."', 'away.)', 'wait...']) expect(endsSentence(w)).toBe(true)
    for (const w of ['St.', 'Mr.', 'Dr.', 'Capt.', 'Fr.', 'Sra.', 'Ud.', 'e.g.', 'i.e.', 'etc.', 'J.', 'today,', '3.5']) expect(endsSentence(w)).toBe(false)
  })

  it('does not split a number or a word still arriving', () => {
    const c = createSpeechChunker()
    expect(c.push('The answer to the question is 3.')).toEqual([])
    expect(c.push('5 meters long, which is quite far.')).toEqual([])
    expect(c.push(' And')).toEqual(['The answer to the question is 3.5 meters long, which is quite far.'])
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
  it('asks for the first sentence while the reply is still streaming, prefetches the next, and plays them all at the chosen speed', async () => {
    localStorage.setItem('bede-voice-speed', 'faster')
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const stream = result.current.openSpeechStream()
    act(() => { stream.push('✨ Good morning, Ada! Let us look at the painting together today, slowly and carefully. ') })
    // The stream has not ended, and the first sentences are already asked for,
    // without the marker.
    await waitFor(() => expect(requests.length).toBe(1))
    expect(requests[0].text).toBe('Good morning, Ada! Let us look at the painting together today, slowly and carefully.')
    expect(result.current.isSpeaking).toBe(true)
    act(() => { stream.push('*nods* What do you notice first? The three women bend low in the golden field. Look at the light. ') })
    // Not fetched ahead until the first piece plays.
    await new Promise((r) => setTimeout(r, 20))
    expect(requests.length).toBe(1)
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(plays.length).toBe(1))
    await waitFor(() => expect(requests.length).toBe(2))
    expect(requests[1].text).toBe('What do you notice first? The three women bend low in the golden field.')
    act(() => { stream.end() })
    // The stream's last piece arrives while the first plays: fetched at once.
    await waitFor(() => expect(requests.length).toBe(3))
    expect(requests[2].text).toBe('Look at the light.')
    endCurrent()
    await act(async () => { requests[1].resolve() })
    await waitFor(() => expect(plays.length).toBe(2))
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
    act(() => { stream.push('One two three four five six seven. ') })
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
    act(() => { stream.push('Good morning, Ada! Let us look at the painting together today. What do you see in it, and what do you notice first of all? More. ') })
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
    act(() => { first.push('This is the first turn of the lesson today. ') })
    await waitFor(() => expect(requests.length).toBe(1))
    // The next turn starts: the turn's own stopSpeech(), then its stream.
    act(() => { result.current.stop() })
    const second = result.current.openSpeechStream()
    act(() => { first.push('a late piece of the first turn. ') })
    act(() => { first.end() })
    act(() => { second.push('This is the second turn of the lesson now. ') })
    await waitFor(() => expect(requests.length).toBe(2))
    expect(requests[1].text).toBe('This is the second turn of the lesson now.')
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
    act(() => { stream.push('Good morning, Ada! Let us look at the painting together today. ') })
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
