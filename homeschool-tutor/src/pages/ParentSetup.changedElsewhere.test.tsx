/**
 * The change check, as a parent meets it (homeschool-api/routers/pod.py).
 * Setup sends back the version of each plan it read; when another device or
 * tab saved first, the save is refused, the parent's own edits stay on the
 * page with a plain message, and only the Reload button replaces them.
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
import { PodConfigChangedError } from '../services/api'

const NAME = 'Sample Learner One'
const stored = (lesson_focus: string, config_version: string) => ({
  student_name: NAME, grade: '4', grade_stage: '3-5', subjects: ['language_arts'], lesson_focus, config_version,
})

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
})
afterEach(() => cleanup())

const note = () => screen.getByPlaceholderText(i18n.t('parentSetup.noteForBedePlaceholder')) as HTMLTextAreaElement

async function clickSave() {
  const save = screen.getAllByRole('button', { name: /begin|open|comenzar|abrir/i }).at(-1) as HTMLButtonElement
  await waitFor(() => expect(save.disabled).toBe(false))
  fireEvent.click(save)
}

async function openAndEdit() {
  render(<MemoryRouter><ParentSetup /></MemoryRouter>)
  await waitFor(() => expect(note().value).toBe('read chapter 2'))
  fireEvent.change(note(), { target: { value: 'my unsaved edit' } })
  const boxes = screen.getAllByRole('checkbox')
  fireEvent.click(boxes[boxes.length - 1]) // the parent acknowledgement
}

describe('Parent Setup change check', () => {
  it('sends back the version it read', async () => {
    m.listPodConfigs.mockResolvedValue([stored('read chapter 2', 'v1')])
    m.savePodConfigs.mockResolvedValue({ [NAME]: 'v2' })
    await openAndEdit()
    await clickSave()
    await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalled())
    expect(m.savePodConfigs.mock.calls[0][3]).toEqual({ [NAME]: 'v1' })
  })

  it('keeps the edits on a 409 and replaces them only when the parent reloads', async () => {
    m.listPodConfigs.mockResolvedValueOnce([stored('read chapter 2', 'v1')])
    m.savePodConfigs.mockRejectedValueOnce(new PodConfigChangedError([NAME]))
    await openAndEdit()
    await clickSave()

    const alert = await screen.findByTestId('setup-changed-elsewhere')
    expect(alert.textContent).toContain(NAME)
    expect(alert.textContent).toContain('Nothing was saved')
    // Nothing the parent typed is gone, and nothing reloaded on its own.
    expect(note().value).toBe('my unsaved edit')
    expect(m.listPodConfigs).toHaveBeenCalledTimes(1)

    m.listPodConfigs.mockResolvedValueOnce([stored('the other device', 'v7')])
    fireEvent.click(screen.getByRole('button', { name: i18n.t('parentSetup.reloadLatest') }))
    await waitFor(() => expect(note().value).toBe('the other device'))
    expect(screen.queryByTestId('setup-changed-elsewhere')).toBeNull()

    m.savePodConfigs.mockResolvedValueOnce({ [NAME]: 'v8' })
    await clickSave()
    await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalledTimes(2))
    expect(m.savePodConfigs.mock.calls[1][3]).toEqual({ [NAME]: 'v7' })
  })

  it('says so in Spanish too', async () => {
    i18n.changeLanguage('es')
    m.listPodConfigs.mockResolvedValue([stored('read chapter 2', 'v1')])
    m.savePodConfigs.mockRejectedValueOnce(new PodConfigChangedError([NAME]))
    await openAndEdit()
    await clickSave()
    const alert = await screen.findByTestId('setup-changed-elsewhere')
    expect(alert.textContent).toContain('No se guardó nada')
    expect(screen.getByRole('button', { name: 'Cargar el plan más reciente' })).toBeTruthy()
  })
})
