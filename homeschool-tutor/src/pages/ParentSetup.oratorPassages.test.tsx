/**
 * Orator's Studio in Parent Setup: a parent pastes passages for a student in
 * grade 3 or above, marks a prayer or Scripture, and the passages are saved
 * with the plan. A younger student is not offered the editor.
 */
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
vi.mock('../services/recitationApi', () => ({
  fetchPassages: vi.fn().mockResolvedValue({
    default: 'greenwood',
    passages: [
      { id: 'over_hill', title: 'Over hill, over dale', play: "A Midsummer Night's Dream", speaker: 'A Fairy', act: 2, scene: 1, lines: 12, note: '' },
      { id: 'greenwood', title: 'Under the greenwood tree', play: 'As You Like It', speaker: 'Amiens', act: 2, scene: 5, lines: 8, note: '' },
    ],
  }),
}))

import ParentSetup from './ParentSetup'

const base = { student_name: 'Sample Learner One', grade: '4', grade_stage: '3-5', subjects: ['history', 'mathematics'] }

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


async function save() {
  const boxes = screen.getAllByRole('checkbox')
  fireEvent.click(boxes[boxes.length - 1])
  const button = screen.getByRole('button', { name: /begin|open/i }) as HTMLButtonElement
  await waitFor(() => expect(button.disabled).toBe(false))
  fireEvent.click(button)
  await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalled())
  return m.savePodConfigs.mock.calls[0][1][0]
}

describe("Orator's Studio passages in Parent Setup", () => {
  it('saves a pasted passage and a marked prayer, and leaves out an empty one', async () => {
    m.listPodConfigs.mockResolvedValue([{ ...base, orator_passages: [{ title: 'Creed', text: 'I believe', kind: 'prayer_or_scripture' }] }])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    const editor = await screen.findByTestId('orator-passages-editor')
    expect((screen.getByLabelText(en.oratorsStudio.setupFaith) as HTMLInputElement).checked).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.setupAdd }))
    const texts = editor.querySelectorAll('textarea')
    fireEvent.change(texts[1], { target: { value: 'QUINCE: Is all our company here?' } })
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.setupAdd }))
    const saved = await save()
    expect(saved.orator_passages).toEqual([
      { title: 'Creed', text: 'I believe', kind: 'prayer_or_scripture' },
      { title: '', text: 'QUINCE: Is all our company here?', kind: 'recitation' },
    ])
  })

  it('is not offered below grade 3', async () => {
    m.listPodConfigs.mockResolvedValue([{ ...base, grade: '2', grade_stage: 'K-2' }])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await screen.findByTestId('recitation-picker')
    expect(screen.queryByTestId('orator-passages-editor')).toBeNull()
  })
})
