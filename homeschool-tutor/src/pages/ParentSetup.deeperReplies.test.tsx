/** "Think longer about each reply": off unless a parent turns it on, saved with that child's plan. */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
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

const base = { student_name: 'Ava', grade: '3', grade_stage: '3-5', subjects: ['language_arts'] }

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

async function saveAfter(plan: object, change?: (box: HTMLInputElement) => void) {
  m.listPodConfigs.mockResolvedValue([plan])
  render(<MemoryRouter><ParentSetup /></MemoryRouter>)
  const box = await screen.findByRole('checkbox', { name: en.parentSetup.deeperReplies }) as HTMLInputElement
  change?.(box)
  const boxes = screen.getAllByRole('checkbox')
  fireEvent.click(boxes[boxes.length - 1]) // the existing parent acknowledgement
  const save = screen.getByRole('button', { name: /begin|open/i }) as HTMLButtonElement
  await waitFor(() => expect(save.disabled).toBe(false))
  fireEvent.click(save)
  await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalled())
  return { box, saved: m.savePodConfigs.mock.calls[0][1][0] }
}

describe('ParentSetup: think longer about each reply', () => {
  it('is off for a plan that says nothing about it', async () => {
    const { saved } = await saveAfter(base, (box) => expect(box.checked).toBe(false))
    expect(saved.deeper_replies).toBe(false)
  })

  it('is saved when a parent turns it on', async () => {
    const { saved } = await saveAfter(base, (box) => fireEvent.click(box))
    expect(saved.deeper_replies).toBe(true)
  })

  it('loads back a saved choice', async () => {
    const { saved } = await saveAfter({ ...base, deeper_replies: true }, (box) => expect(box.checked).toBe(true))
    expect(saved.deeper_replies).toBe(true)
  })
})
