/**
 * The child's voice speed choice (useVoiceSpeed.ts): Normal unless they chose
 * otherwise, remembered per device, and never stuck when storage misbehaves.
 */
import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  currentVoiceRate, readVoiceSpeed, resetVoiceSpeedForTests, useVoiceSpeed,
  VOICE_SPEED_RATES, VOICE_SPEED_STORAGE_KEY, VOICE_SPEEDS,
} from './useVoiceSpeed'

beforeEach(() => { localStorage.clear(); resetVoiceSpeedForTests() })
afterEach(() => { localStorage.clear(); resetVoiceSpeedForTests(); vi.restoreAllMocks() })

describe('useVoiceSpeed', () => {
  it('offers exactly the owner\'s three speeds, slowest first', () => {
    expect(VOICE_SPEEDS).toEqual(['slow', 'normal', 'faster'])
    expect(VOICE_SPEED_RATES).toEqual({ slow: 0.5, normal: 1, faster: 1.5 })
    expect(VOICE_SPEED_STORAGE_KEY).toBe('bede-voice-speed')
  })

  it('is Normal when nothing is stored', () => {
    const { result } = renderHook(() => useVoiceSpeed())
    expect(result.current.speed).toBe('normal')
    expect(result.current.rate).toBe(1)
    expect(currentVoiceRate()).toBe(1)
  })

  it('restores a saved choice', () => {
    localStorage.setItem('bede-voice-speed', 'slow')
    const { result } = renderHook(() => useVoiceSpeed())
    expect(result.current.speed).toBe('slow')
    expect(currentVoiceRate()).toBe(0.5)
  })

  it('falls back to Normal for a stored value it does not recognise', () => {
    for (const bad of ['garbage', '0.5', 'FASTER', '', 'fast']) {
      localStorage.setItem('bede-voice-speed', bad)
      expect(readVoiceSpeed()).toBe('normal')
      const { result, unmount } = renderHook(() => useVoiceSpeed())
      expect(result.current.speed).toBe('normal')
      unmount()
    }
  })

  it('saves a tap, and every instance follows it at once', () => {
    const a = renderHook(() => useVoiceSpeed())
    const b = renderHook(() => useVoiceSpeed())
    act(() => a.result.current.setSpeed('faster'))
    expect(localStorage.getItem('bede-voice-speed')).toBe('faster')
    expect(b.result.current.speed).toBe('faster')
    expect(currentVoiceRate()).toBe(1.5)
  })

  it('still works when storage throws on every read and write', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('blocked') })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('blocked') })
    const { result } = renderHook(() => useVoiceSpeed())
    expect(result.current.speed).toBe('normal')
    expect(currentVoiceRate()).toBe(1)
    act(() => result.current.setSpeed('slow'))
    expect(result.current.speed).toBe('slow')
    // The next line Bede speaks follows the tap even though it is not saved.
    expect(currentVoiceRate()).toBe(0.5)
  })
})
