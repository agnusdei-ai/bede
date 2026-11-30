/**
 * The child's voice speed reaches the audio element Bede's line actually
 * plays on: playbackRate is the chosen multiplier, and pitch is kept (both
 * the standard and the older WebKit switch), so Bede sounds like Bede at
 * every speed. Read off the element play() was called on, not off the helper.
 */
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetVoiceGateForTests, useTextToSpeech } from './useTextToSpeech'
import { resetVoiceSpeedForTests, useVoiceSpeed } from './useVoiceSpeed'

type Played = { el: HTMLAudioElement; rate: number; defaultRate: number; pitch: unknown; webkitPitch: unknown }

let played: Played[] = []
let finishPlayback: (() => void) | null = null

function stubFetch() {
  vi.stubGlobal('fetch', vi.fn((url: string) => String(url).includes('/tutor/voice')
    ? Promise.resolve({ ok: true, json: async () => ({ configured: true, where: 'local', available: true }) })
    : Promise.resolve({
      status: 200,
      headers: new Headers({ 'X-TTS-Configured': 'True' }),
      blob: async () => new Blob(['sample-audio'], { type: 'audio/wav' }),
    })))
}

beforeEach(() => {
  localStorage.clear()
  resetVoiceSpeedForTests()
  resetVoiceGateForTests()
  played = []
  finishPlayback = null
  window.HTMLMediaElement.prototype.play = vi.fn(function (this: HTMLAudioElement) {
    const el = this as HTMLAudioElement & { webkitPreservesPitch?: boolean }
    // The silent unlock clip is not one of Bede's lines.
    if (!el.src.startsWith('data:')) {
      played.push({ el, rate: el.playbackRate, defaultRate: el.defaultPlaybackRate, pitch: el.preservesPitch, webkitPitch: el.webkitPreservesPitch })
      finishPlayback = () => el.onended?.(new Event('ended'))
    }
    return Promise.resolve()
  })
  window.HTMLMediaElement.prototype.pause = vi.fn()
  URL.createObjectURL = vi.fn(() => 'blob:sample-url')
  URL.revokeObjectURL = vi.fn()
  stubFetch()
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  localStorage.clear()
  resetVoiceSpeedForTests()
})

async function speakOneLine(text: string) {
  const { result } = renderHook(() => useTextToSpeech('sample-token'))
  const before = played.length
  act(() => { result.current.speak(text) })
  await waitFor(() => expect(played.length).toBe(before + 1))
  return { tts: result, line: played[played.length - 1] }
}

describe("Bede's voice speed", () => {
  it('plays at Normal (1x) with pitch kept when nothing is chosen', async () => {
    const { line } = await speakOneLine('A sample line.')
    expect(line.rate).toBe(1)
    expect(line.defaultRate).toBe(1)
    expect(line.pitch).toBe(true)
    expect(line.webkitPitch).toBe(true)
  })

  it('plays a saved Slow choice at half speed, pitch kept', async () => {
    localStorage.setItem('bede-voice-speed', 'slow')
    const { line } = await speakOneLine('A sample line.')
    expect(line.rate).toBe(0.5)
    expect(line.defaultRate).toBe(0.5)
    expect(line.pitch).toBe(true)
    expect(line.webkitPitch).toBe(true)
  })

  it('a tap applies to the next line Bede speaks', async () => {
    const speed = renderHook(() => useVoiceSpeed())
    act(() => speed.result.current.setSpeed('faster'))
    const { line } = await speakOneLine('A sample line.')
    expect(line.rate).toBe(1.5)
  })

  it('a tap while Bede is speaking changes the line already playing', async () => {
    const speed = renderHook(() => useVoiceSpeed())
    const { line } = await speakOneLine('A sample line.')
    expect(line.el.playbackRate).toBe(1)
    act(() => speed.result.current.setSpeed('slow'))
    expect(line.el.playbackRate).toBe(0.5)
    expect(line.el.preservesPitch).toBe(true)
    act(() => finishPlayback?.())
  })
})
