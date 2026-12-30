/**
 * The learner's name said the family's way (owner report 2026-12-10): each
 * piece the hook sends to /tutor/speak carries the name Bede uses and the
 * plan's respelling, read from the session at the moment the piece is sent,
 * and nothing when the plan has none.
 */
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetVoiceGateForTests, useTextToSpeech } from './useTextToSpeech'
import { resetVoiceSpeedForTests } from './useVoiceSpeed'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'

let bodies: Record<string, unknown>[] = []

beforeEach(() => {
  localStorage.clear()
  resetVoiceSpeedForTests()
  resetVoiceGateForTests()
  bodies = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (String(url).includes('/tutor/voice')) {
      return Promise.resolve({ ok: true, json: async () => ({ configured: true, where: 'local', available: true }) })
    }
    bodies.push(JSON.parse(String(init?.body)))
    return Promise.resolve({ status: 204, headers: new Headers({ 'X-TTS-Configured': 'True' }) })
  }))
  window.HTMLMediaElement.prototype.play = vi.fn(() => Promise.resolve())
  window.HTMLMediaElement.prototype.pause = vi.fn()
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  act(() => { useSessionStore.getState().logout() })
})

const config = (extra: Partial<SessionConfig>) => ({
  student_name: 'johnny_1', grade: '3', grade_stage: '3-5', subjects: ['mathematics'], ...extra,
}) as unknown as SessionConfig

describe('useTextToSpeech: the name goes with the line', () => {
  it('sends the name and its respelling with each piece', async () => {
    act(() => { useSessionStore.setState({ sessionConfig: config({ preferred_name: 'Johnny', name_pronunciation: 'JAH-nee' }) }) })
    const { result } = renderHook(() => useTextToSpeech('tok'))
    act(() => { result.current.speak('Good morning, Johnny!') })
    await waitFor(() => expect(bodies.length).toBe(1))
    expect(bodies[0]).toEqual({ text: 'Good morning, Johnny!', name: 'Johnny', name_pronunciation: 'JAH-nee' })
  })

  it('sends the text alone when the plan has no respelling', async () => {
    act(() => { useSessionStore.setState({ sessionConfig: config({ preferred_name: 'Johnny' }) }) })
    const { result } = renderHook(() => useTextToSpeech('tok'))
    act(() => { result.current.speak('Good morning, Johnny!') })
    await waitFor(() => expect(bodies.length).toBe(1))
    expect(bodies[0]).toEqual({ text: 'Good morning, Johnny!' })
  })
})
