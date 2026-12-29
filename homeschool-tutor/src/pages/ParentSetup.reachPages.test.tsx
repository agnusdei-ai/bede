/**
 * A parent who has just signed in can reach Progress, the Pod page and the
 * real deletion from Setup without saving first, and Setup never pretends to
 * have removed a child the server still holds.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'

const m = vi.hoisted(() => ({
  listPodConfigs: vi.fn(),
  savePodConfigs: vi.fn(),
  deleteStudentData: vi.fn(),
  fetchHouseholdConsent: vi.fn(),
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
    fetchHouseholdConsent: m.fetchHouseholdConsent,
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
const household = (students: object[] = [], extra = {}) => ({
  needs_consent: false, install_ack: true, notice_hash: 'h', notice_version: '1', notice_text: '', students, ...extra,
})
const DELETE = 'Delete all data…'

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  m.savePodConfigs.mockResolvedValue({})
  m.fetchHouseholdConsent.mockResolvedValue(household())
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

describe('the delete confirmation', () => {
  it('stays closed after the parent canceled it and came back', async () => {
    m.listPodConfigs.mockResolvedValue([child('Ana')])
    let back: (n: number) => void = () => {}
    function Back() { const go = useNavigate(); back = (n) => go(n); return null }
    render(
      <MemoryRouter initialEntries={['/setup']}>
        <Back />
        <Routes>
          <Route path="/setup" element={<ParentSetup />} />
          <Route path="/pod" element={<PodDashboard />} />
          <Route path="/progress" element={<ProgressStub />} />
        </Routes>
      </MemoryRouter>,
    )
    fireEvent.click(await button(DELETE))
    await screen.findByText("Permanently delete Ana's data?")
    fireEvent.click(await button('Cancel'))
    expect(screen.queryByText("Permanently delete Ana's data?")).toBeNull()
    fireEvent.click(await button('Edit Pod'))
    await screen.findByDisplayValue('Ana')
    act(() => back(-1))
    expect(await screen.findByRole('heading', { name: 'Ana' })).toBeTruthy()
    expect(screen.queryByText("Permanently delete Ana's data?")).toBeNull()
  })
})

describe('leaving Setup with changes that are not saved', () => {
  afterEach(() => { vi.restoreAllMocks() })

  it.each(['Pod Dashboard', 'View Progress', DELETE])('asks before "%s" drops them, and stays on No', async (name) => {
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false)
    m.listPodConfigs.mockResolvedValue([child('Ana')])
    open()
    fireEvent.change(await screen.findByDisplayValue('Ana'), { target: { value: 'Anna' } })
    fireEvent.click(await button(name))
    expect(ask).toHaveBeenCalledWith(i18n.t('parentSetup.unsavedChanges'))
    expect(screen.getByDisplayValue('Anna')).toBeTruthy()
    ask.mockReturnValue(true)
    fireEvent.click(await button(name))
    await waitFor(() => expect(screen.queryByDisplayValue('Anna')).toBeNull())
  })

  it('does not ask when nothing changed, or a change was put back', async () => {
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false)
    m.listPodConfigs.mockResolvedValue([child('Ana')])
    open()
    const name = await screen.findByDisplayValue('Ana')
    fireEvent.change(name, { target: { value: 'Anna' } })
    fireEvent.change(name, { target: { value: 'Ana' } })
    fireEvent.click(await button('View Progress'))
    expect(await screen.findByText('progress for Ana')).toBeTruthy()
    expect(ask).not.toHaveBeenCalled()
  })
})

describe('a child whose lessons are paused, or whose consent was withdrawn', () => {
  const Ben = { student_name: 'Ben', consented: true, stale: false }
  const save = async (label: RegExp = /Open Pod Dashboard/) => {
    fireEvent.click(screen.getByRole('checkbox', { name: /I understand that Bede/ }))
    await waitFor(async () => expect(((await button(label)) as HTMLButtonElement).disabled).toBe(false))
    fireEvent.click(await button(label))
  }
  const sent = () => m.savePodConfigs.mock.calls.map((c) => [c[1].map((s: { student_name: string }) => s.student_name), c[2]])

  it.each([
    ['paused', { student_name: 'Ana', consented: true, stale: false, paused: true }, false],
    ['withdrawn', { student_name: 'Ana', consented: false, stale: false, withdrawn: true }, true],
  ])('is left out (%s) so the other child can be saved, without agreeing again', async (_why, ana, needs_consent) => {
    m.fetchHouseholdConsent.mockResolvedValue(household([ana, Ben], { install_ack: false, needs_consent }))
    m.listPodConfigs.mockResolvedValue([child('Ana'), child('Ben')])
    open()
    await screen.findByDisplayValue('Ben')
    await save()
    // Both are on the Pod page, and only Ben was sent.
    expect(await screen.findByRole('heading', { name: 'Ana' })).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Ben' })).toBeTruthy()
    expect(sent()).toEqual([[['Ben'], null]])
  })

  it('says a paused child’s own changes were not saved, and keeps them on the page', async () => {
    m.fetchHouseholdConsent.mockResolvedValue(
      household([{ student_name: 'Ana', consented: true, stale: false, paused: true }, Ben]))
    m.listPodConfigs.mockResolvedValue([child('Ana'), child('Ben')])
    open()
    await screen.findByDisplayValue('Ben')
    fireEvent.change(screen.getAllByRole('combobox', { name: i18n.t('parentSetup.grade') })[0], { target: { value: '4' } })
    await save()
    expect(await screen.findByText(i18n.t('parentSetup.pausedNotSaved', { names: 'Ana' }))).toBeTruthy()
    expect(sent()).toEqual([[['Ben'], null]])
    expect((screen.getAllByRole('combobox', { name: i18n.t('parentSetup.grade') })[0] as HTMLSelectElement).value).toBe('4')
  })

  it('sends nothing when the only child is paused, and says why', async () => {
    m.fetchHouseholdConsent.mockResolvedValue(
      household([{ student_name: 'Ana', consented: true, stale: false, paused: true }]))
    m.listPodConfigs.mockResolvedValue([child('Ana')])
    open()
    await screen.findByDisplayValue('Ana')
    await save(/Begin Session/)
    expect(await screen.findByText('Bede is paused for Ana, so nothing was saved.')).toBeTruthy()
    expect(m.savePodConfigs).not.toHaveBeenCalled()
  })

  it('still lets the parent agree again for a withdrawn child who is the only one', async () => {
    m.fetchHouseholdConsent.mockResolvedValue(household(
      [{ student_name: 'Ana', consented: false, stale: false, withdrawn: true }], { install_ack: false, needs_consent: true }))
    m.listPodConfigs.mockResolvedValue([child('Ana')])
    open()
    await screen.findByDisplayValue('Ana')
    fireEvent.click(screen.getByRole('checkbox', { name: /I understand that Bede/ }))
    expect(((await button(/Begin Session/)) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getAllByRole('checkbox', { name: /parent or legal guardian/ }).at(-1)!)
    fireEvent.click(await button(/Begin Session/))
    await waitFor(() => expect(sent()).toEqual([[['Ana'], 'h']]))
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
