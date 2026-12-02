/**
 * Two pieces ahead, and nothing stale ever plays (owner direction 2026-12-02,
 * "keep Bede's sentences whole on slow connections"; docs/VOICE_SETUP.md,
 * "Keeping Bede's voice smooth on a slow connection").
 *
 * On a slow connection the next piece used to be asked for only once the
 * one before it had arrived, so a piece that took longer to download than
 * the last took to play left a silence mid-reply. Now up to PREFETCH_AHEAD
 * pieces are fetched while one plays. Each of those belongs to the turn it
 * was asked in: a stop(), a new turn, a barge-in, muting or leaving the
 * screen drops every one of them, and one that comes back late never plays.
 * The timing lines this adds to the debug panel carry numbers, never words.
 *
 * Every test drives the real hook with the real chunker: what reaches
 * /tutor/speak is what the chunker made.
 */
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { clearDebugEntries, getDebugEntries } from './debugBus'
import {
  PREFETCH_AHEAD, createSpeechChunker, resetVoiceGateForTests, splitForSpeech, useTextToSpeech,
} from './useTextToSpeech'
import { resetVoiceSpeedForTests } from './useVoiceSpeed'

const REPLY = Array.from({ length: 10 }, (_, i) =>
  `Sentence number ${i + 1} tells the story of the sea, the ships, and the patient sailors who crossed it long ago.`).join(' ')

type Req = { text: string; signal: AbortSignal; resolve: () => void; fail: () => void; aheadAtAsk: number }
let requests: Req[] = []
let plays: { src: string; el: HTMLAudioElement }[] = []
let created: string[] = []
let revoked: string[] = []

beforeEach(() => {
  localStorage.clear()
  resetVoiceSpeedForTests()
  resetVoiceGateForTests()
  clearDebugEntries()
  requests = []
  plays = []
  created = []
  revoked = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (String(url).includes('/tutor/voice')) {
      return Promise.resolve({ ok: true, json: async () => ({ configured: true, where: 'local', available: true }) })
    }
    const text = JSON.parse(String(init?.body)).text as string
    return new Promise((resolve, reject) => {
      const signal = init!.signal!
      // A server whose answer was already on its way when the turn ended:
      // the abort does not stop it arriving.
      if (!text.includes('Already sent')) signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
      requests.push({
        text, signal, aheadAtAsk: requests.length - plays.length,
        fail: () => reject(new TypeError('Load failed')),
        resolve: () => resolve({
          status: 200,
          headers: new Headers({ 'X-TTS-Configured': 'True' }),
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

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  localStorage.clear()
})

const endCurrent = () => act(() => { plays[plays.length - 1].el.onended?.(new Event('ended')) })
const settle = () => new Promise((r) => setTimeout(r, 30))
const spokenText = (i: number) => plays[i].src // blob:<n>:<bytes> (bytes = the piece's own text length)

describe('up to two pieces are fetched ahead of the one playing', () => {
  it('asks for the first piece alone, then keeps exactly PREFETCH_AHEAD ahead, never more', async () => {
    const pieces = splitForSpeech(REPLY)
    expect(pieces.length).toBeGreaterThan(PREFETCH_AHEAD + 2)
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    await settle()
    expect(requests.length).toBe(1) // the first sound waits on one request only
    for (let i = 0; i < pieces.length; i++) {
      // Every outstanding request is answered at once, as on a fast network:
      // the only thing holding more back is the hook's own limit.
      await act(async () => { for (const r of requests) r.resolve() })
      await waitFor(() => expect(plays.length).toBe(i + 1))
      await waitFor(() => expect(requests.length).toBe(Math.min(i + 1 + PREFETCH_AHEAD, pieces.length)))
      endCurrent()
    }
    expect(requests.map((r) => r.text)).toEqual(pieces)
    // When each was asked for, no more than PREFETCH_AHEAD pieces were waiting
    // beyond the one about to play.
    for (const r of requests) expect(r.aheadAtAsk).toBeLessThanOrEqual(PREFETCH_AHEAD)
    await waitFor(() => expect(result.current.isSpeaking).toBe(false))
  })

  it('plays pieces in order even when a later one arrives first', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(requests.length).toBe(3))
    // Piece 3 comes back before piece 2.
    await act(async () => { requests[2].resolve() })
    endCurrent()
    await settle()
    expect(plays.length).toBe(1) // piece 3 does not jump the queue
    await act(async () => { requests[1].resolve() })
    await waitFor(() => expect(plays.length).toBe(2))
    endCurrent()
    await waitFor(() => expect(plays.length).toBe(3))
    expect([spokenText(1), spokenText(2)].map((s) => Number(s.split(':')[2])))
      .toEqual([requests[1].text.length, requests[2].text.length])
  })

  it('a piece that fails is skipped silently, and the next plays in order', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(requests.length).toBe(3))
    await act(async () => { requests[1].fail(); requests[2].resolve() })
    endCurrent()
    await waitFor(() => expect(plays.length).toBe(2))
    expect(Number(spokenText(1).split(':')[2])).toBe(requests[2].text.length)
    expect(result.current.isSpeaking).toBe(true)
  })
})

describe('every piece ahead belongs to its turn', () => {
  it('stop() mid-prefetch drops both pieces ahead; nothing more is asked or played', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(requests.length).toBe(3))
    act(() => { result.current.stop() })
    expect(requests.slice(1).every((r) => r.signal.aborted)).toBe(true)
    await settle()
    expect(requests.length).toBe(3)
    expect(plays.length).toBe(1)
    expect(result.current.isSpeaking).toBe(false)
  })

  it('a new turn while two pieces sit downloaded: neither plays, and their audio is never opened', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(requests.length).toBe(3))
    // Both pieces ahead are downloaded and waiting while piece 1 plays.
    await act(async () => { requests[1].resolve(); requests[2].resolve() })
    await settle()
    // The next turn: its stopSpeech(), then its own line.
    act(() => { result.current.stop() })
    act(() => { result.current.speak('A new turn begins here.') })
    await waitFor(() => expect(requests.length).toBe(4))
    expect(requests[3].text).toBe('A new turn begins here.')
    await act(async () => { requests[3].resolve() })
    await waitFor(() => expect(plays.length).toBe(2))
    expect(Number(spokenText(1).split(':')[2])).toBe('A new turn begins here.'.length)
    // Only the two pieces that actually played were ever given an audio URL.
    expect(created.length).toBe(2)
  })

  it('a stale request that resolves after the next turn started never plays', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak('First turn, first piece. ' + REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    act(() => { result.current.stop() })
    act(() => { result.current.speak('The second turn.') })
    await waitFor(() => expect(requests.length).toBe(2))
    // The first turn's request answers late, after its own abort.
    await act(async () => { requests[0].resolve() })
    await settle()
    expect(plays.length).toBe(0)
    await act(async () => { requests[1].resolve() })
    await waitFor(() => expect(plays.length).toBe(1))
    expect(Number(spokenText(0).split(':')[2])).toBe('The second turn.'.length)
  })

  it('an answer that arrives despite its abort still never plays', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak('Already sent, this answer comes back anyway. ' + REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    act(() => { result.current.stop() })
    act(() => { result.current.speak('The second turn.') })
    await waitFor(() => expect(requests.length).toBe(2))
    await act(async () => { requests[0].resolve() })
    await settle()
    expect(plays.length).toBe(0)
    expect(created.length).toBe(0)
    await act(async () => { requests[1].resolve() })
    await waitFor(() => expect(plays.length).toBe(1))
    expect(Number(spokenText(0).split(':')[2])).toBe('The second turn.'.length)
  })

  it('a barge-in on a streaming reply drops the pieces ahead and every later push', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const stream = result.current.openSpeechStream()
    act(() => { stream.push(REPLY + ' ') })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(requests.length).toBe(3))
    act(() => { result.current.stop() })
    act(() => { stream.push('Never spoken at all. ') })
    act(() => { stream.end() })
    await settle()
    expect(requests.length).toBe(3)
    expect(requests.slice(1).every((r) => r.signal.aborted)).toBe(true)
    expect(plays.length).toBe(1)
  })

  it('muting drops the pieces ahead', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(requests.length).toBe(3))
    act(() => { result.current.toggle() })
    expect(requests.slice(1).every((r) => r.signal.aborted)).toBe(true)
  })

  it('leaving the screen drops the pieces ahead, and none plays', async () => {
    const { result, unmount } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    await act(async () => { requests[0].resolve() })
    await waitFor(() => expect(requests.length).toBe(3))
    unmount()
    expect(requests.slice(1).every((r) => r.signal.aborted)).toBe(true)
    await settle()
    expect(plays.length).toBe(1)
  })

  it('every audio URL opened is released', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const pieces = splitForSpeech(REPLY)
    act(() => { result.current.speak(REPLY) })
    for (let i = 0; i < pieces.length; i++) {
      await waitFor(() => expect(requests.length).toBeGreaterThan(i))
      await act(async () => { for (const r of requests) r.resolve() })
      await waitFor(() => expect(plays.length).toBe(i + 1))
      endCurrent()
    }
    await waitFor(() => expect(result.current.isSpeaking).toBe(false))
    expect(created.length).toBe(pieces.length)
    expect([...revoked].sort()).toEqual([...created].sort())
  })
})

describe('the timing lines', () => {
  it('report piece, size, fetch time, gap and how many are ahead, and never a word of the reply', async () => {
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
    const fetched = lines.filter((l) => l.startsWith('TTS piece fetched'))
    expect(fetched[0]).toMatch(/^TTS piece fetched gen=\d+ idx=0 chars=\d+ ms=\d+ bytes=\d+ ok$/)
    const started = lines.filter((l) => l.startsWith('TTS backend playback STARTED'))
    expect(started[0]).toMatch(/idx=0 gap_ms=first ahead=\d$/)
    expect(started[1]).toMatch(/idx=1 gap_ms=\d+ ahead=\d$/)
    for (const l of [...fetched, ...started]) {
      for (const w of ['Zanzibar', 'marmalade', 'lighthouse', 'Sentence', 'sailors']) expect(l).not.toContain(w)
    }
  })
})

describe('what reaches /tutor/speak is what the chunker made', () => {
  it('a streamed reply is asked for in exactly the chunker\'s pieces, each sentence whole', async () => {
    const reply = 'Good morning! This is how I like to live, quietly and with books. '
      + 'Yesterday I read the whole chapter about the wind, and then we went to a live show in town. '
      + 'Please wind the clock before bed.'
    const c = createSpeechChunker()
    const expected: string[] = []
    for (let i = 0; i < reply.length; i += 9) expected.push(...c.push(reply.slice(i, i + 9)))
    expected.push(...c.end())
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const stream = result.current.openSpeechStream()
    for (let i = 0; i < reply.length; i += 9) act(() => { stream.push(reply.slice(i, i + 9)) })
    act(() => { stream.end() })
    for (let i = 0; i < expected.length; i++) {
      await waitFor(() => expect(requests.length).toBeGreaterThan(i))
      await act(async () => { for (const r of requests) r.resolve() })
      await waitFor(() => expect(plays.length).toBe(i + 1))
      endCurrent()
    }
    expect(requests.map((r) => r.text)).toEqual(expected)
    expect(requests.some((r) => r.text.includes('This is how I like to live, quietly and with books.'))).toBe(true)
    for (const r of requests) expect(/[.!?]$/.test(r.text)).toBe(true)
  })
})
