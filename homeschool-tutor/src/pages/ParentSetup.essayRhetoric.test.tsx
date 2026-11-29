/**
 * The Essay Studio rhetoric-stage setting (docs/ESSAY_STUDIO.md, "Exercises"):
 * grades 6-12, default 9, shown only for a grade 6-12 student, and saved
 * with that child's config.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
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

const base = { student_name: 'Sample Learner One', grade: '1', grade_stage: 'K-2', subjects: ['language_arts'] }

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('parent-token', 'parent')
    useSessionStore.getState().setPodStudents([])
  })
  m.savePodConfigs.mockReset()
  m.listPodConfigs.mockReset()
  m.savePodConfigs.mockResolvedValue(undefined)
})

const upper = { ...base, grade: '7', grade_stage: '6-8', subjects: ['language_arts'] }
async function expand() {
  const toggles = await screen.findAllByRole('button', { name: i18n.t('parentSetup.sessionContextOptional') })
  for (const toggle of toggles) fireEvent.click(toggle)
}
const select = () => screen.getByTestId('essay-rhetoric-from-grade') as HTMLSelectElement

async function saveAll() {
  const boxes = screen.getAllByRole('checkbox')
  fireEvent.click(boxes[boxes.length - 1]) // the existing parent acknowledgement
  const save = screen.getAllByRole('button', { name: /begin|open/i }).at(-1) as HTMLButtonElement
  await waitFor(() => expect(save.disabled).toBe(false))
  fireEvent.click(save)
  await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalled())
  return m.savePodConfigs.mock.calls[0][1][0]
}

describe('ParentSetup Essay Studio rhetoric stage', () => {
  it('offers grades 6-12, defaults to 9, and saves the choice', async () => {
    m.listPodConfigs.mockResolvedValue([upper])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await expand()
    await screen.findByTestId('essay-rhetoric-from-grade')
    expect(select().value).toBe('9')
    expect([...select().options].map((o) => o.value)).toEqual(['6', '7', '8', '9', '10', '11', '12'])
    expect(screen.getByText(en.essayStudio.setupRhetoricHint)).toBeTruthy()
    fireEvent.change(select(), { target: { value: '8' } })
    expect((await saveAll()).essay_rhetoric_from_grade).toBe(8)
  })

  it('loads a saved value back, and cleans one outside 6-12 to the default', async () => {
    m.listPodConfigs.mockResolvedValue([{ ...upper, essay_rhetoric_from_grade: 11 }])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await expand()
    await screen.findByTestId('essay-rhetoric-from-grade')
    expect(select().value).toBe('11')
    cleanup()
    document.body.innerHTML = ''
    act(() => useSessionStore.getState().setPodStudents([]))
    m.listPodConfigs.mockResolvedValue([{ ...upper, essay_rhetoric_from_grade: 3 }])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await expand()
    await screen.findByTestId('essay-rhetoric-from-grade')
    expect(select().value).toBe('9')
  })

  it('is not shown, and not sent, below grade 6', async () => {
    m.listPodConfigs.mockResolvedValue([{ ...base, grade: '4', grade_stage: '3-5', subjects: ['history'] }])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await expand()
    expect(screen.queryByTestId('essay-rhetoric-from-grade')).toBeNull()
    expect('essay_rhetoric_from_grade' in (await saveAll())).toBe(false)
  })

  it('has the label and hint in both languages', () => {
    for (const key of ['setupRhetoricLabel', 'setupRhetoricHint', 'setupGrade'] as const) {
      expect(en.essayStudio[key]).toBeTruthy()
      expect(es.essayStudio[key]).toBeTruthy()
    }
  })
})
