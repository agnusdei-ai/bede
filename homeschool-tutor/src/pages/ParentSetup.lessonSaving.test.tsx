/**
 * "Keep this child's lesson conversations": off for a new or older saved
 * student, and what the parent ticks is what gets saved with the plan.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'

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

const base = { student_name: 'Sample Learner One', grade: '4', grade_stage: '3-5', subjects: ['history'] }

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

// The setting is in the per-student optional panel, collapsed by default.
async function openPanel() {
  const toggles = await screen.findAllByRole('button', { name: i18n.t('parentSetup.sessionContextOptional') })
  fireEvent.click(toggles[0])
  return await screen.findByTestId('save-lesson-conversations') as HTMLInputElement
}

async function saveAll() {
  const boxes = screen.getAllByRole('checkbox')
  fireEvent.click(boxes[boxes.length - 1]) // the existing parent acknowledgement
  const save = screen.getByRole('button', { name: new RegExp(i18n.t('parentSetup.beginSession')) }) as HTMLButtonElement
  await waitFor(() => expect(save.disabled).toBe(false))
  fireEvent.click(save)
  await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalled())
  return m.savePodConfigs.mock.calls[0][1][0]
}

describe('ParentSetup lesson saving', () => {
  it('is off for a student saved before the setting existed, and saves off', async () => {
    m.listPodConfigs.mockResolvedValue([base])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    const box = await openPanel()
    expect(box.checked).toBe(false)
    expect((await saveAll()).save_lesson_conversations).toBe(false)
  })

  it('saves on when the parent ticks it', async () => {
    m.listPodConfigs.mockResolvedValue([base])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    fireEvent.click(await openPanel())
    expect((await saveAll()).save_lesson_conversations).toBe(true)
  })

  it('loads a saved on back as on', async () => {
    m.listPodConfigs.mockResolvedValue([{ ...base, save_lesson_conversations: true }])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    const box = await openPanel()
    expect(box.checked).toBe(true)
  })
})
