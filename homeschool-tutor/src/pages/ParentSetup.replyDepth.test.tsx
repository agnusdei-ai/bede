/** How long Bede thinks: Automatic unless a parent chooses Quicker or Deeper, and the learner may
 *  choose for their own sitting unless the parent switches that off. Saved with that child's plan. */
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

async function saveAfter(plan: object, change?: (select: HTMLSelectElement, choice: HTMLInputElement) => void) {
  m.listPodConfigs.mockResolvedValue([plan])
  render(<MemoryRouter><ParentSetup /></MemoryRouter>)
  const select = await screen.findByRole('combobox', { name: en.parentSetup.replyDepth }) as HTMLSelectElement
  const choice = screen.getByRole('checkbox', { name: /choose during a lesson/i }) as HTMLInputElement
  change?.(select, choice)
  const boxes = screen.getAllByRole('checkbox')
  fireEvent.click(boxes[boxes.length - 1]) // the existing parent acknowledgement
  const save = screen.getByRole('button', { name: /begin|open/i }) as HTMLButtonElement
  await waitFor(() => expect(save.disabled).toBe(false))
  fireEvent.click(save)
  await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalled())
  return { select, choice, saved: m.savePodConfigs.mock.calls[0][1][0] }
}

describe('ParentSetup: how long Bede thinks', () => {
  it('is Automatic, with the learner allowed to choose, for a plan that says nothing about it', async () => {
    const { saved } = await saveAfter(base, (select, choice) => {
      expect(select.value).toBe('auto')
      expect(choice.checked).toBe(true)
    })
    expect(saved.reply_depth).toBe('auto')
    expect(saved.deeper_replies).toBe(false)
    expect(saved.student_reply_choice).toBe(true)
  })

  it('saves Quicker, and Deeper with the earlier switch kept in step', async () => {
    let r = await saveAfter(base, (select) => fireEvent.change(select, { target: { value: 'quicker' } }))
    expect(r.saved.reply_depth).toBe('quicker')
    cleanup(); m.savePodConfigs.mockClear()
    r = await saveAfter(base, (select) => fireEvent.change(select, { target: { value: 'deeper' } }))
    expect(r.saved.reply_depth).toBe('deeper')
    expect(r.saved.deeper_replies).toBe(true)
  })

  it('lets the parent switch off the learner choosing', async () => {
    const { saved } = await saveAfter(base, (_s, choice) => fireEvent.click(choice))
    expect(saved.student_reply_choice).toBe(false)
  })

  it('reads a plan saved with the earlier switch as Deeper', async () => {
    const { saved } = await saveAfter({ ...base, deeper_replies: true }, (select) => expect(select.value).toBe('deeper'))
    expect(saved.reply_depth).toBe('deeper')
  })

  it('never offers anything above Deeper', async () => {
    const { select } = await saveAfter(base)
    expect([...select.options].map((o) => o.value)).toEqual(['auto', 'quicker', 'deeper'])
  })
})
