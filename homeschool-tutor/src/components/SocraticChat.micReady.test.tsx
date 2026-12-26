/**
 * The chat tells the child to talk only once the microphone is really
 * listening, and says plainly when a press ended before it was (owner's
 * iPhone test, 2026-12-02: the mic took 3 to 9 seconds to open and every
 * short press was lost). Drives the real SocraticChat with the voice hook's
 * state controlled.
 */
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import SocraticChat from './SocraticChat'
import { MIC_GETTING_READY } from '../utils/micStatus'

const voice = vi.hoisted(() => ({ state: { isListening: false, isMicLive: false, micError: null as string | null } }))
vi.mock('../hooks/useHybridVoiceInput', () => ({
  useHybridVoiceInput: () => ({
    ...voice.state,
    isTranscribing: false, interim: '', isSupported: true,
    clearMicError: () => { voice.state.micError = null },
    start: vi.fn(), startHold: vi.fn(), release: vi.fn(), stop: vi.fn(), prewarm: vi.fn(), cancelPrewarm: vi.fn(),
  }),
}))

const CONFIG = { student_name: 'Ada', grade: '4', grade_stage: '3-5', subjects: ['nature_study'] } as unknown as SessionConfig

beforeEach(() => {
  i18n.changeLanguage('en')
  voice.state = { isListening: false, isMicLive: false, micError: null }
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 404 })))
  Element.prototype.scrollIntoView = vi.fn()
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('child-token', 'child')
    useSessionStore.getState().setSessionConfig(CONFIG)
    useSessionStore.getState().startSession()
  })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const box = () => screen.getByRole('textbox') as HTMLTextAreaElement

describe('the mic tells the child when to talk', () => {
  it('says wait while the mic opens and Talk now once it listens', () => {
    voice.state = { isListening: true, isMicLive: false, micError: null }
    const { rerender } = render(<SocraticChat />)
    expect(box().placeholder).toBe(i18n.t('chat.micGettingReady'))
    voice.state = { isListening: true, isMicLive: true, micError: null }
    rerender(<SocraticChat />)
    expect(box().placeholder).toBe(i18n.t('chat.placeholderHoldListening'))
    expect(box().placeholder).toMatch(/^Talk now/)
  })

  it('a press that ended before the mic listened gets its own plain message', () => {
    voice.state = { isListening: false, isMicLive: false, micError: 'mic-not-ready' }
    render(<SocraticChat />)
    expect(screen.getByText(i18n.t('chat.micNotReady'), { exact: false })).toBeTruthy()
    expect(screen.queryByText(/talking a bit closer|something's wrong/)).toBeNull()
  })
  it('shows the mic state in visible words, not only in a tooltip or placeholder', () => {
    voice.state = { isListening: false, isMicLive: false, micError: null }
    const { rerender } = render(<SocraticChat />)
    const status = screen.getByTestId('mic-status')
    // Mounted before anything happens, so the change is announced.
    expect(status.getAttribute('aria-live')).toBe('polite')
    expect(status.textContent).toBe('')

    voice.state = { isListening: true, isMicLive: false, micError: null }
    rerender(<SocraticChat />)
    expect(screen.getByTestId('mic-status')).toBe(status)
    expect(status.textContent).toBe(i18n.t('chat.micGettingReady'))

    voice.state = { isListening: true, isMicLive: true, micError: null }
    rerender(<SocraticChat />)
    expect(status.textContent).toMatch(/^Talk now/)
  })

  it('gives the getting-ready mic a solid, active look, never the pale amber that read as off', () => {
    voice.state = { isListening: true, isMicLive: false, micError: null }
    const { container, rerender } = render(<SocraticChat />)
    const mic = () => container.querySelector('button.touch-none') as HTMLButtonElement
    expect(mic().className).toContain(MIC_GETTING_READY)
    expect(mic().className).not.toMatch(/amber/)
    expect(mic().querySelector('.animate-spin')).not.toBeNull()
    voice.state = { isListening: true, isMicLive: true, micError: null }
    rerender(<SocraticChat />)
    expect(mic().className).toContain('bg-gradient-to-br')
    expect(mic().className).toContain('ring-4')
  })

  it('says it in Spanish too', async () => {
    await i18n.changeLanguage('es')
    voice.state = { isListening: true, isMicLive: true, micError: null }
    render(<SocraticChat />)
    expect(screen.getByTestId('mic-status').textContent).toMatch(/^Habla ahora/)
  })
})
