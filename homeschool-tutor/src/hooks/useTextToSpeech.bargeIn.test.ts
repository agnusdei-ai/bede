/**
 * Barge-in is a hard guarantee: after stop(), nothing Bede was saying can
 * still be heard, whatever the hook believed was playing (owner's iPhone
 * test, 2026-12-02: a reply played on for 35 seconds through six mic
 * presses, and its 'ended' handler was still attached when it finished, so
 * no stop() had ever reached it). Mirrors
 * demo/src/useTextToSpeech.bargeIn.test.ts.
 *
 * jsdom plays nothing, so each test gives the shared element a real notion
 * of "audible": play() makes it audible, pause() silences it.
 */
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { clearDebugEntries, getDebugEntries } from './debugBus'
import { resetVoiceGateForTests, useTextToSpeech } from './useTextToSpeech'

let el: HTMLAudioElement | null = null
let audible = false
let playImpl: () => Promise<void> = () => Promise.resolve()

beforeEach(() => {
  resetVoiceGateForTests()
  clearDebugEntries()
  el = null
  audible = false
  playImpl = () => Promise.resolve()
  vi.stubGlobal('fetch', vi.fn(async () => ({
    ok: true, status: 200,
    headers: new Headers({ 'X-TTS-Configured': 'True' }),
    json: async () => ({ configured: true, where: 'cloud', available: true }),
    blob: async () => new Blob(['sample-audio'], { type: 'audio/aac' }),
  })))
  URL.createObjectURL = vi.fn(() => `blob:piece-${Math.random()}`)
  URL.revokeObjectURL = vi.fn()
  window.HTMLMediaElement.prototype.play = vi.fn(function (this: HTMLAudioElement) {
    if (this.getAttribute('src')?.startsWith('data:')) return Promise.resolve()
    el = this
    Object.defineProperty(this, 'paused', { configurable: true, get: () => !audible })
    audible = true
    return playImpl()
  })
  window.HTMLMediaElement.prototype.pause = vi.fn(function () { audible = false })
})

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

const LINE = 'Sample line.'
const logs = () => getDebugEntries().map((e) => e.message)

async function speaking() {
  const hook = renderHook(() => useTextToSpeech('sample-token'))
  act(() => { void hook.result.current.speak(LINE) })
  await waitFor(() => expect(el).not.toBeNull())
  await waitFor(() => expect(hook.result.current.isSpeaking).toBe(true))
  return hook
}

describe('stop() silences Bede whatever the hook believes', () => {
  it('silences audio the hook already counted as finished', async () => {
    const { result } = await speaking()
    // The piece ends, then the element sounds again with no event at all
    // (the shape of the iPhone trace: playing while the hook was idle).
    act(() => { el!.onended?.(new Event('ended')) })
    await waitFor(() => expect(result.current.isSpeaking).toBe(false))
    audible = true
    act(() => { result.current.stop() })
    expect(audible).toBe(false)
  })

  it('a stray error event (the replaced source) does not end the piece early', async () => {
    const { result } = await speaking()
    expect(el!.error ?? null).toBeNull()
    act(() => { el!.onerror?.(new Event('error')) })
    await new Promise((r) => setTimeout(r, 20))
    expect(result.current.isSpeaking).toBe(true)
    act(() => { result.current.stop() })
    expect(audible).toBe(false)
  })

  it('a refused play() whose element plays anyway is still Bede speaking', async () => {
    playImpl = () => Promise.reject(new DOMException('The operation was aborted.', 'AbortError'))
    const { result } = await speaking()
    await new Promise((r) => setTimeout(r, 20))
    expect(audible).toBe(true)
    expect(result.current.isSpeaking).toBe(true)
    act(() => { result.current.stop() })
    expect(audible).toBe(false)
  })

  it('a play() that resolves after stop() is paused at once and never counted as started', async () => {
    let release!: () => void
    playImpl = () => new Promise<void>((r) => { release = r })
    const { result } = await speaking()
    act(() => { result.current.stop() })
    audible = true // the platform starts it anyway once play() resolves
    await act(async () => { release() })
    expect(audible).toBe(false)
    expect(logs().some((m) => m.includes('playback STARTED'))).toBe(false)
  })

  it('the element starting a superseded source again is paused', async () => {
    const { result } = await speaking()
    act(() => { result.current.stop() })
    // e.g. a platform resuming the element after an audio-session interruption
    audible = true
    act(() => { el!.dispatchEvent(new Event('play')) })
    expect(audible).toBe(false)
    expect(logs()).toContain('TTS superseded audio tried to play: paused')
  })

  it('leaving a screen silences only that screen\'s own audio', async () => {
    const { result } = await speaking()
    const other = renderHook(() => useTextToSpeech('sample-token'))
    other.unmount()
    expect(audible).toBe(true)
    expect(result.current.isSpeaking).toBe(true)
    act(() => { result.current.stop() })
  })
})
