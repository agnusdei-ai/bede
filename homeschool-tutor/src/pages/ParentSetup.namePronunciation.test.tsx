/**
 * "How to say this name" (owner report 2026-12-10: Bede's voice said Mateo as
 * "Ma-tee-yo"). An optional respelling per child, next to the preferred name,
 * saved with that child's plan and sent with each line Bede's voice speaks
 * (hooks/useTextToSpeech.ts's speakRequestBody), so the local voice says the
 * name the family's way. Labelled in English and Spanish.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import { useSessionStore } from '../store/sessionStore'
import { speakRequestBody } from '../hooks/useTextToSpeech'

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

const base = { student_name: 'Mateo', grade: '3', grade_stage: '3-5', subjects: ['language_arts'] }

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

describe('ParentSetup: how to say this name', () => {
  it('has a label, an example and a hint in English and Spanish', () => {
    for (const key of ['namePronunciation', 'namePronunciationPlaceholder', 'namePronunciationHint'] as const) {
      expect(en.parentSetup[key]).toBeTruthy()
      expect(es.parentSetup[key]).toBeTruthy()
      expect(es.parentSetup[key]).not.toBe(en.parentSetup[key])
    }
  })

  it('round-trips: a saved respelling loads back, and the one typed is what gets saved', async () => {
    m.listPodConfigs.mockResolvedValue([{ ...base, name_pronunciation: 'mah-TAY-oh' }])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    const field = await screen.findByLabelText(en.parentSetup.namePronunciation) as HTMLInputElement
    expect(field.value).toBe('mah-TAY-oh')
    fireEvent.change(field, { target: { value: '  mah-TAY-oh-oh ' } })
    const boxes = screen.getAllByRole('checkbox')
    fireEvent.click(boxes[boxes.length - 1]) // the existing parent acknowledgement
    const save = screen.getByRole('button', { name: /begin|open/i }) as HTMLButtonElement
    await waitFor(() => expect(save.disabled).toBe(false))
    fireEvent.click(save)
    await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalled())
    expect(m.savePodConfigs.mock.calls[0][1][0].name_pronunciation).toBe('mah-TAY-oh-oh')
  })

  it('an empty field saves nothing, so a plan without one is unchanged', async () => {
    m.listPodConfigs.mockResolvedValue([base])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    const field = await screen.findByLabelText(en.parentSetup.namePronunciation) as HTMLInputElement
    expect(field.value).toBe('')
    const boxes = screen.getAllByRole('checkbox')
    fireEvent.click(boxes[boxes.length - 1])
    const save = screen.getByRole('button', { name: /begin|open/i }) as HTMLButtonElement
    await waitFor(() => expect(save.disabled).toBe(false))
    fireEvent.click(save)
    await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalled())
    expect(m.savePodConfigs.mock.calls[0][1][0].name_pronunciation).toBeUndefined()
  })
})

describe('speakRequestBody: what each spoken line carries', () => {
  it('sends the name Bede uses and the respelling, and nothing else about the learner', () => {
    const body = speakRequestBody('Good morning, Mateo!', {
      student_name: 'mateo_g', preferred_name: 'Mateo', name_pronunciation: 'mah-TAY-oh',
    })
    expect(body).toEqual({ text: 'Good morning, Mateo!', name: 'Mateo', name_pronunciation: 'mah-TAY-oh' })
  })

  it('sends the text alone when no respelling is set, or there is no learner', () => {
    expect(speakRequestBody('Hello.', { student_name: 'Mateo' })).toEqual({ text: 'Hello.' })
    expect(speakRequestBody('Hello.', { student_name: 'Mateo', name_pronunciation: '  ' })).toEqual({ text: 'Hello.' })
    expect(speakRequestBody('Hello.', null)).toEqual({ text: 'Hello.' })
  })
})
