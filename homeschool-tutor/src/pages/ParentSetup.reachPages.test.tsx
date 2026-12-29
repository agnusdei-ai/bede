/**
 * A parent who has just signed in can reach Progress, the Pod page and the
 * real deletion from Setup without saving first, and Setup never pretends to
 * have removed a child the server still holds.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter, Route, Routes } from 'react-router'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'

const m = vi.hoisted(() => ({
  listPodConfigs: vi.fn(),
  savePodConfigs: vi.fn(),
  deleteStudentData: vi.fn(),
}))

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    listPodConfigs: m.listPodConfigs,
    savePodConfigs: m.savePodConfigs,
    deleteStudentData: m.deleteStudentData,
    fetchChildPins: vi.fn().mockResolvedValue({}),
    fetchRosterCapacity: vi.fn().mockResolvedValue(null),
    fetchNarrationAssessments: vi.fn().mockResolvedValue([]),
    fetchLearnerProfile: vi.fn().mockResolvedValue(null),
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
import PodDashboard from './PodDashboard'

const child = (student_name: string, extra = {}) => ({
  student_name, grade: '3', grade_stage: '3-5', subjects: ['history', 'art_music'], config_version: `v-${student_name}`, ...extra,
})

function ProgressStub() {
  return <p>progress for {useSessionStore((s) => s.podStudents).map((s) => s.student_name).join(', ')}</p>
}

const open = () => render(
  <MemoryRouter initialEntries={['/setup']}>
    <Routes>
      <Route path="/setup" element={<ParentSetup />} />
      <Route path="/pod" element={<PodDashboard />} />
      <Route path="/progress" element={<ProgressStub />} />
      <Route path="/session" element={<p>lesson</p>} />
    </Routes>
  </MemoryRouter>,
)
const button = (name: string | RegExp) => screen.findByRole('button', { name })
const DELETE = 'Delete all data…'

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  m.savePodConfigs.mockResolvedValue({})
  m.deleteStudentData.mockResolvedValue(undefined)
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('parent-token', 'parent')
  })
})
afterEach(() => { cleanup(); vi.clearAllMocks(); sessionStorage.clear() })

describe('a one-child family, just signed in', () => {
  it('opens Progress for the saved child without saving', async () => {
    m.listPodConfigs.mockResolvedValue([child('Ana')])
    open()
    fireEvent.click(await button('View Progress'))
    expect(await screen.findByText('progress for Ana')).toBeTruthy()
    expect(m.savePodConfigs).not.toHaveBeenCalled()
  })

  it('opens the Pod page and comes back to Setup', async () => {
    m.listPodConfigs.mockResolvedValue([child('Ana')])
    open()
    fireEvent.click(await button('Pod Dashboard'))
    expect(await screen.findByRole('heading', { name: 'Ana' })).toBeTruthy()
    // The change check's version is not part of a child's plan.
    expect(useSessionStore.getState().podStudents[0]).not.toHaveProperty('config_version')
    fireEvent.click(await button('Edit Pod'))
    expect(await screen.findByDisplayValue('Ana')).toBeTruthy()
  })

  it('offers neither page before any child is saved', async () => {
    m.listPodConfigs.mockResolvedValue([])
    open()
    await waitFor(() => expect(m.listPodConfigs).toHaveBeenCalled())
    expect(screen.queryByRole('button', { name: 'View Progress' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Pod Dashboard' })).toBeNull()
  })

  it('keeps nothing when the parent signed out before the plans arrived', async () => {
    let answer: (v: unknown) => void = () => {}
    m.listPodConfigs.mockReturnValue(new Promise((r) => { answer = r }))
    open()
    await waitFor(() => expect(m.listPodConfigs).toHaveBeenCalled())
    act(() => useSessionStore.getState().logout())
    await act(async () => answer([child('Ana')]))
    expect(useSessionStore.getState().podStudents).toEqual([])
  })
})

describe('removing a child in Setup', () => {
  it('sends a saved child to the typed confirmation, and deletes only after it', async () => {
    m.listPodConfigs.mockResolvedValue([child('Ana'), child('Ben')])
    open()
    await screen.findByDisplayValue('Ben')
    expect(screen.queryByTitle('Remove student')).toBeNull()
    fireEvent.click(screen.getAllByRole('button', { name: DELETE })[1])
    expect(await screen.findByText("Permanently delete Ben's data?")).toBeTruthy()
    expect(m.deleteStudentData).not.toHaveBeenCalled()
    const confirm = await button('Delete Permanently')
    expect((confirm as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Ben' } })
    fireEvent.click(confirm)
    await waitFor(() => expect(m.deleteStudentData).toHaveBeenCalledWith('parent-token', 'Ben'))
  })

  it('keeps the trash icon for a card that was never saved, and only there', async () => {
    m.listPodConfigs.mockResolvedValue([child('Ana')])
    open()
    const name = await screen.findByDisplayValue('Ana')
    fireEvent.click(await button(i18n.t('parentSetup.addAnotherStudent')))
    expect(screen.getAllByTitle('Remove student')).toHaveLength(1)
    // Retyping a saved child's name does not turn the card into a new one.
    fireEvent.change(name, { target: { value: 'Anna' } })
    expect(screen.getAllByTitle('Remove student')).toHaveLength(1)
    fireEvent.click(screen.getByTitle('Remove student'))
    expect(screen.getByDisplayValue('Anna')).toBeTruthy()
    expect(screen.queryByTitle('Remove student')).toBeNull()
  })

  it('keeps a saved child on the Pod page after a save that renamed the card', async () => {
    m.listPodConfigs.mockResolvedValue([child('Ana'), child('Ben')])
    open()
    fireEvent.change(await screen.findByDisplayValue('Ben'), { target: { value: 'Benito' } })
    fireEvent.click(screen.getByRole('checkbox', { name: /I understand that Bede/ }))
    fireEvent.click(await button(/Open Pod Dashboard/))
    expect(await screen.findByRole('heading', { name: 'Benito' })).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Ben' })).toBeTruthy()
  })
})

describe('the companion mode', () => {
  it('is shown as saved and sent back unchanged by the next save', async () => {
    m.listPodConfigs.mockResolvedValue([child('Ana', { companion_mode: 'guided' })])
    const { container } = open()
    await screen.findByDisplayValue('Ana')
    fireEvent.click(within(container).getByRole('checkbox', { name: /I understand that Bede/ }))
    fireEvent.click(await button('Begin Session with Bede'))
    await waitFor(() => expect(m.savePodConfigs).toHaveBeenCalled())
    expect(m.savePodConfigs.mock.calls[0][1][0].companion_mode).toBe('guided')
  })
})
