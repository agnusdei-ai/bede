/**
 * Essay Studio's readiness gate (docs/ESSAY_STUDIO.md, "Grades 3-5"): the
 * parent's confirmation is shown only for grades 3-5, off by default, and
 * saved with that child's config.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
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

async function expand() {
  const toggles = await screen.findAllByRole('button', { name: i18n.t('parentSetup.sessionContextOptional') })
  for (const toggle of toggles) fireEvent.click(toggle)
}

async function saveAll() {
  const boxes = screen.getAllByRole('checkbox')
  fireEvent.click(boxes[boxes.length - 1]) // the existing parent acknowledgement
  const save = screen.getAllByRole('button', { name: /begin|open/i }).at(-1) as HTMLButtonElement
  await waitFor(() => expect(save.disabled).toBe(false))
  fireEvent.click(save)
  await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalled())
  return m.savePodConfigs.mock.calls[0][1][0]
}

afterEach(() => cleanup())

const middle = { ...base, grade: '4', grade_stage: '3-5', subjects: ['language_arts'] }

describe('ParentSetup Essay Studio readiness gate', () => {
  it('asks only for grades 3-5, starts unticked, and saves the confirmation', async () => {
    m.listPodConfigs.mockResolvedValue([middle])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await expand()
    const box = await screen.findByTestId('essay-ready-to-write') as HTMLInputElement
    expect(box.checked).toBe(false)
    expect(screen.getByText(en.essayStudio.setupReadyHint)).toBeTruthy()
    fireEvent.click(box)
    expect((await saveAll()).essay_ready_to_write).toBe(true)
  })

  it('sends nothing when left unticked', async () => {
    m.listPodConfigs.mockResolvedValue([middle])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await expand()
    await screen.findByTestId('essay-ready-to-write')
    expect('essay_ready_to_write' in (await saveAll())).toBe(false)
  })

  it('is not offered outside grades 3-5', async () => {
    m.listPodConfigs.mockResolvedValue([{ ...base, grade: '7', grade_stage: '6-8' }])
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await expand()
    await screen.findByTestId('essay-rhetoric-from-grade')
    expect(screen.queryByTestId('essay-ready-to-write')).toBeNull()
  })

  it('has Spanish copy', () => {
    expect(es.essayStudio.setupReadyHint).toBeTruthy()
    expect(es.essayStudio.setupReadyLabel).toContain('{{name}}')
  })
})
