/**
 * The demo's voice speed reaches the audio element Bede's line actually
 * plays on, as in the app (homeschool-tutor's useTextToSpeech.speed.test.ts):
 * playbackRate is the chosen multiplier and pitch is kept. Read off the
 * element play() was called on, for EVERY piece of a line, since the demo
 * speaks a long reply a sentence at a time (speechPieces.ts).
 */
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useTextToSpeech } from './useTextToSpeech'
import { resetVoiceSpeedForTests, useVoiceSpeed } from './useVoiceSpeed'
import { splitForSpeech } from './speechPieces'

type Played = { el: HTMLAudioElement; rate: number; defaultRate: number; pitch: unknown; webkitPitch: unknown }

let played: Played[] = []

beforeEach(() => {
  localStorage.clear()
  resetVoiceSpeedForTests()
  played = []
  window.HTMLMediaElement.prototype.play = vi.fn(function (this: HTMLAudioElement) {
    const el = this as HTMLAudioElement & { webkitPreservesPitch?: boolean }
    if (!el.src.startsWith('data:')) {
      played.push({ el, rate: el.playbackRate, defaultRate: el.defaultPlaybackRate, pitch: el.preservesPitch, webkitPitch: el.webkitPreservesPitch })
    }
    return Promise.resolve()
  })
  window.HTMLMediaElement.prototype.pause = vi.fn()
  URL.createObjectURL = vi.fn(() => 'blob:sample-url')
  URL.revokeObjectURL = vi.fn()
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({
    status: 200,
    headers: new Headers({ 'X-TTS-Configured': 'True' }),
    blob: async () => new Blob(['sample-audio'], { type: 'audio/wav' }),
  })))
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  localStorage.clear()
  resetVoiceSpeedForTests()
})

const finishCurrent = () => played[played.length - 1].el.onended?.(new Event('ended'))

describe("the demo's voice speed", () => {
  it('plays at Normal (1x) with pitch kept when nothing is chosen', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { void result.current.speak('A sample line.') })
    await waitFor(() => expect(played.length).toBe(1))
    expect(played[0]).toMatchObject({ rate: 1, defaultRate: 1, pitch: true, webkitPitch: true })
    await act(async () => { finishCurrent() })
  })

  it('plays every piece of a long reply at a saved Slow choice, pitch kept', async () => {
    localStorage.setItem('bede-voice-speed', 'slow')
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const reply = 'This is one sample sentence that Bede reads aloud to the visitor. '.repeat(12).trim()
    const pieces = splitForSpeech(reply).length
    expect(pieces).toBeGreaterThan(2)
    act(() => { void result.current.speak(reply) })
    await waitFor(() => expect(played.length).toBe(1))
    for (let i = 1; i < pieces; i++) {
      await act(async () => { finishCurrent() })
      await waitFor(() => expect(played.length).toBe(i + 1))
    }
    await act(async () => { finishCurrent() })
    for (const piece of played) expect(piece).toMatchObject({ rate: 0.5, defaultRate: 0.5, pitch: true, webkitPitch: true })
  })

  it('a tap while Bede is speaking changes the line already playing', async () => {
    const speed = renderHook(() => useVoiceSpeed())
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { void result.current.speak('A sample line.') })
    await waitFor(() => expect(played.length).toBe(1))
    expect(played[0].el.playbackRate).toBe(1)
    act(() => speed.result.current.setSpeed('faster'))
    expect(played[0].el.playbackRate).toBe(1.5)
    expect(played[0].el.preservesPitch).toBe(true)
    await act(async () => { finishCurrent() })
  })
})
