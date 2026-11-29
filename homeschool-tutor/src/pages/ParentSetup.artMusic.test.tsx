/**
 * Art & Music is always part of the plan (owner ruling 2026-11-29: the arts
 * are mandatory, with Shakespeare recitation folded into Art & Music). Its
 * card cannot be unticked, every preset includes it, a saved plan without it
 * gets it back, and the Shakespeare passage the parent picks is saved.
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

const artCard = () => screen.getByRole('button', { name: /Art & Music/ })

async function save() {
  const boxes = screen.getAllByRole('checkbox')
  fireEvent.click(boxes[boxes.length - 1])
  const button = screen.getByRole('button', { name: /begin|open/i }) as HTMLButtonElement
  await waitFor(() => expect(button.disabled).toBe(false))
  fireEvent.click(button)
  await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalled())
  return m.savePodConfigs.mock.calls[0][1][0]
}

describe('Art & Music is always in the plan', () => {
  it('shows as included even when a saved plan left it out, and cannot be unticked', async () => {
    m.listPodConfigs.mockResolvedValue([base])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await screen.findByTestId('recitation-picker')
    expect(artCard().getAttribute('aria-pressed')).toBe('true')
    expect(artCard().getAttribute('aria-disabled')).toBe('true')
    expect(artCard().textContent).toContain(en.parentSetup.subjectAlwaysIncludedShort)
    fireEvent.click(artCard())
    expect(artCard().getAttribute('aria-pressed')).toBe('true')
    expect((await save()).subjects).toContain('art_music')
  })

  it('every preset includes it', async () => {
    m.listPodConfigs.mockResolvedValue([base])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await screen.findByTestId('recitation-picker')
    fireEvent.click(screen.getByRole('button', { name: new RegExp(en.parentSetup.companionModeBookCompanion) }))
    expect(artCard().getAttribute('aria-pressed')).toBe('true')
    expect((await save()).subjects).toEqual(['living_books', 'morning_time', 'mathematics', 'art_music'])
  })

  it('saves the Shakespeare passage the parent picks', async () => {
    m.listPodConfigs.mockResolvedValue([{ ...base, recitation_passage: 'greenwood' }])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    const select = await screen.findByLabelText(en.recitation.pickerLabel) as HTMLSelectElement
    await waitFor(() => expect(select.disabled).toBe(false))
    expect(select.value).toBe('greenwood')
    fireEvent.change(select, { target: { value: 'over_hill' } })
    expect((await save()).recitation_passage).toBe('over_hill')
  })

  it('the default choice saves no passage, so the grade decides', async () => {
    m.listPodConfigs.mockResolvedValue([base])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await screen.findByTestId('recitation-picker')
    expect((await save()).recitation_passage).toBeNull()
  })
})
