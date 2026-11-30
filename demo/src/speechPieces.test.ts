/**
 * The demo speaks a line in the same pieces as the app (owner direction
 * 2026-11-30: the demo and the product both speak in Bede's local voice).
 * Both copies are run here and must agree, and the demo's voice hook is
 * driven to show it asks for the pieces in order, prefetches the next, and
 * drops the rest on stop().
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
  })

  it.each([
    REPLY,
    'Good morning. Let us begin.',
    Array.from({ length: 80 }, (_, i) => `word${i}`).join(' '),
    'One, two, three, four, five, six, seven, eight, nine, ten, eleven, twelve, thirteen, fourteen, fifteen, sixteen, seventeen, eighteen, nineteen, twenty, twenty-one, twenty-two, twenty-three, twenty-four, twenty-five.',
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
  it('asks for the first piece alone, prefetches the next, and plays every piece', async () => {
    const pieces = demo.splitForSpeech(REPLY)
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { void result.current.speak(REPLY) })
    await waitFor(() => expect(requests.length).toBe(1))
    for (let i = 0; i < pieces.length; i++) {
      await act(async () => { requests[i].resolve() })
      await waitFor(() => expect(plays.length).toBe(i + 1))
      if (i + 1 < pieces.length) await waitFor(() => expect(requests.length).toBe(i + 2))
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
    await waitFor(() => expect(requests.length).toBe(2))
    act(() => { result.current.stop() })
    expect(requests[1].signal.aborted).toBe(true)
    await new Promise((r) => setTimeout(r, 30))
    expect(requests.length).toBe(2)
    expect(plays.length).toBe(1)
  })
})
