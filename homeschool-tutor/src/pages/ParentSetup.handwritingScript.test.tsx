/**
 * The per-child handwriting style for Letter Time (docs/K2_PRACTICE.md
 * §5.2, decision 40(c), owner ruling 2026-11-29): three styles, pre-cursive
 * by default, shown only for a K-2 student, and saved with that child's
 * config, so the practice routes read the family's own choice.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import { useSessionStore } from '../store/sessionStore'
import { DEFAULT_HANDWRITING_SCRIPT, HANDWRITING_SCRIPTS } from '../types'

const m = vi.hoisted(() => ({ listPodConfigs: vi.fn(), savePodConfigs: vi.fn() }))

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    listPodConfigs: m.listPodConfigs,
    savePodConfigs: m.savePodConfigs,
    fetchChildPins: vi.fn().mockResolvedValue({}),
    fetchHouseholdConsent: vi.fn().mockResolvedValue({
      needs_consent: false, install_ack: true, notice_hash: 'h', notice_version: '1', notice_text: '', students: [],
    }),
    fetchSystemStatus: vi.fn().mockResolvedValue({
      voice_profiles_enrolled: 0, student_names: [], locale: 'en', encryption: 'AES', key_storage: 'db',
      audit_log: 'on', usage: { estimated_cost_usd: 0 }, license: null,
    }),
    isFeedbackEnabled: vi.fn().mockResolvedValue(false),
  }
})
vi.mock('../services/voiceApi', () => ({ listVoiceProfiles: vi.fn().mockResolvedValue([]) }))

import ParentSetup from './ParentSetup'

const base = { student_name: 'Sample Learner One', grade: '1', grade_stage: 'K-2', subjects: ['language_arts'] }

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('parent-token', 'parent')
  })
  m.savePodConfigs.mockResolvedValue(undefined)
})
afterEach(() => { cleanup(); vi.clearAllMocks(); sessionStorage.clear() })

const radio = (key: string) => screen.getByRole('radio', { name: new RegExp(i18n.t(`parentSetup.handwritingScript_${key}`)) })

describe('ParentSetup handwriting style', () => {
  it('defaults to pre-cursive, the owner’s ruling', async () => {
    expect(DEFAULT_HANDWRITING_SCRIPT).toBe('pre_cursive')
    m.listPodConfigs.mockResolvedValue([base])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await screen.findByTestId('handwriting-script')
    expect(radio('pre_cursive').getAttribute('aria-checked')).toBe('true')
    expect(radio('ball_and_stick').getAttribute('aria-checked')).toBe('false')
  })

  it('round-trips: a saved style loads back, and the one picked is what gets saved', async () => {
    m.listPodConfigs.mockResolvedValue([{ ...base, handwriting_script: 'continuous_stroke' }])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await screen.findByTestId('handwriting-script')
    expect(radio('continuous_stroke').getAttribute('aria-checked')).toBe('true')
    fireEvent.click(radio('ball_and_stick'))
    expect(radio('ball_and_stick').getAttribute('aria-checked')).toBe('true')
    const boxes = screen.getAllByRole('checkbox')
    fireEvent.click(boxes[boxes.length - 1]) // the existing parent acknowledgement
    const save = screen.getByRole('button', { name: /begin|open/i }) as HTMLButtonElement
    await waitFor(() => expect(save.disabled).toBe(false))
    fireEvent.click(save)
    await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalled())
    expect(m.savePodConfigs.mock.calls[0][1][0].handwriting_script).toBe('ball_and_stick')
  })

  it('reads an unknown saved value as the default, never an error', async () => {
    m.listPodConfigs.mockResolvedValue([{ ...base, handwriting_script: 'copperplate' }])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await screen.findByTestId('handwriting-script')
    expect(radio('pre_cursive').getAttribute('aria-checked')).toBe('true')
  })

  it('is not shown for a student past grade 2', async () => {
    m.listPodConfigs.mockResolvedValue([{ ...base, grade: '4', grade_stage: '3-5', subjects: ['history'] }])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await screen.findByText(i18n.t('parentSetup.beginSession'))
    expect(screen.queryByTestId('handwriting-script')).toBeNull()
  })

  it('has every label in both languages', () => {
    const keys = ['handwritingScriptLabel', 'handwritingScriptHelp',
      ...HANDWRITING_SCRIPTS.flatMap((v) => [`handwritingScript_${v}`, `handwritingScript_${v}Help`])]
    for (const key of keys) {
      expect((en.parentSetup as Record<string, string>)[key], key).toBeTruthy()
      expect((es.parentSetup as Record<string, string>)[key], key).toBeTruthy()
    }
  })
})
