/** The parent's Today screen, and the two ways to it. */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import { deriveLocalDate, useSessionStore } from '../store/sessionStore'

const m = vi.hoisted(() => ({
  listPodConfigs: vi.fn(), saveTodayPlan: vi.fn(), clearTodayPlan: vi.fn(), fetchBooks: vi.fn(),
  fetchStudentConfig: vi.fn(),
}))

vi.mock('../services/api', async (orig) => ({
  ...(await orig<typeof import('../services/api')>()),
  listPodConfigs: m.listPodConfigs,
  saveTodayPlan: m.saveTodayPlan,
  clearTodayPlan: m.clearTodayPlan,
  fetchBooks: m.fetchBooks,
  fetchStudentConfig: m.fetchStudentConfig,
  fetchChildPins: vi.fn().mockResolvedValue({}),
  fetchRosterCapacity: vi.fn().mockResolvedValue(null),
  fetchNarrationAssessments: vi.fn().mockResolvedValue([]),
  fetchLearnerProfile: vi.fn().mockResolvedValue(null),
  fetchHouseholdConsent: vi.fn().mockResolvedValue({ needs_consent: false, students: [] }),
  fetchSystemStatus: vi.fn().mockRejectedValue(new Error('none')),
  isFeedbackEnabled: vi.fn().mockResolvedValue(false),
}))
vi.mock('../services/voiceApi', () => ({ listVoiceProfiles: vi.fn().mockResolvedValue([]) }))
vi.mock('../hooks/useParentName', () => ({ useParentName: () => ['', () => {}] }))

import TodayPlan from './TodayPlan'
import ParentSetup from './ParentSetup'
import PodDashboard from './PodDashboard'
import { CollectionPausedError, ParentalConsentRequiredError } from '../services/api'

const child = (extra = {}) => ({
  student_name: 'Sample Ada', grade: '4', grade_stage: '3-5' as const,
  subjects: ['mathematics', 'history', 'art_music'] as const, config_version: 'v1', ...extra,
})

function at(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/today" element={<TodayPlan />} />
        <Route path="/setup" element={<ParentSetup />} />
        <Route path="/pod" element={<PodDashboard />} />
        <Route path="/session" element={<p>lesson screen</p>} />
      </Routes>
    </MemoryRouter>,
  )
}
const click = async (name: string | RegExp) => fireEvent.click(await screen.findByRole('button', { name }))
const savedBody = () => m.saveTodayPlan.mock.calls.at(-1)![2]
const saveButton = () => screen.getByRole('button', { name: "Save today's plan" }) as HTMLButtonElement

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  m.listPodConfigs.mockResolvedValue([child()])
  m.fetchBooks.mockImplementation(async (_t, _y, subject) => [{ id: 'b1', title: `Sample ${subject} book`, author: 'A. Sample', subject }])
  m.saveTodayPlan.mockImplementation(async (_t, _n, body) => ({ today: body, config_version: 'v2' }))
  m.clearTodayPlan.mockResolvedValue({ config_version: 'v3' })
  act(() => {
    useSessionStore.getState().logout({ forgetPlace: true })
    useSessionStore.getState().setAuth('parent-token', 'parent')
  })
})
afterEach(() => { cleanup(); vi.clearAllMocks(); sessionStorage.clear() })

describe('the Today screen', () => {
  it('starts from the usual plan, says which day it is, and saves the new order', async () => {
    at('/today')
    await click('Move History & Geography up')
    const spoken = new Date().toLocaleDateString('en', { weekday: 'long', month: 'long', day: 'numeric' })
    expect(screen.getByText(`For today, ${spoken}. It ends at midnight.`)).toBeTruthy()
    await click("Save today's plan")
    await screen.findByText(`Saved for ${spoken}. Sample Ada's screen will show this plan.`)
    expect(m.saveTodayPlan.mock.calls[0][1]).toBe('Sample Ada')
    expect(savedBody().date).toBe(deriveLocalDate(new Date()))
    expect(savedBody().items.map((i: { subject: string }) => i.subject)).toEqual(['history', 'mathematics', 'art_music'])
  })

  it('has no way to remove Art & Music, and adds an activity and a note', async () => {
    at('/today')
    await screen.findByRole('button', { name: 'Remove Mathematics' })
    expect(screen.queryByRole('button', { name: 'Remove Art & Music' })).toBeNull()
    fireEvent.change(screen.getByLabelText('Activity'), { target: { value: 'Sample walk' } })
    await click('Add to the list')
    fireEvent.change(screen.getByLabelText('A note for your child to read'), { target: { value: 'Sample note' } })
    await click('5 minutes more for Sample walk')
    await click("Save today's plan")
    await waitFor(() => expect(m.saveTodayPlan).toHaveBeenCalled())
    expect(savedBody().child_note).toBe('Sample note')
    expect(savedBody().items.at(-1)).toMatchObject({ kind: 'activity', title: 'Sample walk', minutes: 20 })
    expect(savedBody().items.at(-1).id).toMatch(/^[0-9a-f]{12}$/)
  })

  it('offers a book only for book-list subjects, and a pick fills the focus', async () => {
    at('/today')
    const picker = await screen.findByRole('combobox', { name: /History & Geography$/ })
    expect(screen.queryByRole('combobox', { name: /book.*: Mathematics$/i })).toBeNull()
    expect(m.fetchBooks.mock.calls.map((c) => [c[1], c[2]])).toEqual([[4, 'history']])
    fireEvent.change(picker, { target: { value: 'b1' } })
    await click("Save today's plan")
    await waitFor(() => expect(m.saveTodayPlan).toHaveBeenCalled())
    expect(savedBody().items[1].focus).toBe('Sample history book by A. Sample')
  })

  it('opens on the plan already saved for today, and clearing goes back to the usual one', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    m.listPodConfigs.mockResolvedValue([child({
      today: { date: deriveLocalDate(new Date()), child_note: 'Sample saved note',
        items: [{ kind: 'subject', subject: 'art_music', focus: '', minutes: 15 }] },
    })])
    at('/today')
    await screen.findByDisplayValue('Sample saved note')
    expect(screen.queryByRole('button', { name: 'Remove Mathematics' })).toBeNull()
    await click('Use the usual plan today')
    await screen.findByText('Done. Today follows the usual plan.')
    expect(m.clearTodayPlan).toHaveBeenCalledWith('parent-token', 'Sample Ada')
    expect(screen.getByRole('button', { name: 'Remove Mathematics' })).toBeTruthy()
  })

  it('marks a subject outside the usual plan and offers a course learner none', async () => {
    at('/today')
    await click('Start with a full day (2 hours 30 minutes)')
    expect(screen.getAllByText('Not in the usual plan').length).toBeGreaterThan(0)
    cleanup()
    m.listPodConfigs.mockResolvedValue([child({ grade: '8', grade_stage: '6-8', grade8_curriculum: { week: 1, pathway: 'algebra' } })])
    at('/today')
    await click('Start with a full day (2 hours 30 minutes)')
    expect(screen.queryByText('Not in the usual plan')).toBeNull()
    // Only a usual subject the day left out can be added back.
    const add = screen.getByRole('combobox', { name: 'Add a subject' }) as HTMLSelectElement
    expect([...add.options].map((o) => o.value)).toEqual(['', 'history'])
  })

  it('warns about the time limit and the eye rest, and blocks only a day over 150 minutes', async () => {
    m.listPodConfigs.mockResolvedValue([child({ session_cap_minutes: 120, screen_time_limit_minutes: 40 })])
    at('/today')
    await screen.findByText('An eye rest comes after 40 minutes of screen time, so the day will take longer.')
    await click('Start with a full day (2 hours 30 minutes)')
    expect(screen.getByText('150 minutes, 170 with breaks')).toBeTruthy()
    expect(screen.getByText(/The time limit is 120 minutes.*in Setup/)).toBeTruthy()
    expect(screen.queryByText(/A day can hold up to/)).toBeNull()
    expect(saveButton().disabled).toBe(false)
    await click('5 minutes more for Mathematics')
    expect(screen.getByText(/A day can hold up to 2 hours 30 minutes/)).toBeTruthy()
    expect(saveButton().disabled).toBe(true)
  })

  it('will not save while an activity is typed and not added', async () => {
    at('/today')
    await screen.findByRole('button', { name: "Save today's plan" })
    fireEvent.change(screen.getByLabelText('Activity'), { target: { value: 'Sample walk' } })
    expect(saveButton().disabled).toBe(true)
    expect(screen.getByText(/haven't added it/)).toBeTruthy()
    await click('Add to the list')
    expect(saveButton().disabled).toBe(false)
  })

  it("keeps each child's unsaved typing when the parent switches child", async () => {
    m.listPodConfigs.mockResolvedValue([child(), child({ student_name: 'Sample Ben' })])
    at('/today')
    const picker = await screen.findByRole('combobox', { name: 'Child' })
    fireEvent.change(screen.getByLabelText('A note for your child to read'), { target: { value: 'For Ada' } })
    fireEvent.change(picker, { target: { value: 'Sample Ben' } })
    expect(screen.queryByDisplayValue('For Ada')).toBeNull()
    fireEvent.change(picker, { target: { value: 'Sample Ada' } })
    expect(screen.getByDisplayValue('For Ada')).toBeTruthy()
  })

  it('keeps typed focus lines through a ready-made day, and asks before dropping an activity', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    at('/today')
    await screen.findByRole('button', { name: "Save today's plan" })
    const focus = () => screen.getAllByLabelText('Book, page or focus (your child sees this)')[0] as HTMLInputElement
    fireEvent.change(focus(), { target: { value: 'page 12' } })
    await click('Start with a full day (2 hours 30 minutes)')
    expect(confirm).not.toHaveBeenCalled()
    expect(screen.getAllByDisplayValue('page 12')).toHaveLength(1)
    fireEvent.change(screen.getByLabelText('Activity'), { target: { value: 'Sample walk' } })
    await click('Add to the list')
    await click('Start with a shorter day')
    expect(confirm).toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Remove Sample walk' })).toBeTruthy()
    confirm.mockRestore()
  })

  it('asks before a ready-made day drops a typed focus line or an added subject', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    at('/today')
    await screen.findByRole('button', { name: "Save today's plan" })
    // History is not in the full day, so its focus line would go.
    const history = () => screen.getAllByLabelText('Book, page or focus (your child sees this)')[1] as HTMLInputElement
    fireEvent.change(history(), { target: { value: 'Sample chapter' } })
    await click('Start with a full day (2 hours 30 minutes)')
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(history().value).toBe('Sample chapter')
    fireEvent.change(history(), { target: { value: '' } })
    // A subject the parent added, with nothing typed on it.
    fireEvent.change(screen.getByRole('combobox', { name: 'Add a subject' }), { target: { value: 'science' } })
    await click('Start with a full day (2 hours 30 minutes)')
    expect(confirm).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('button', { name: 'Remove Science' })).toBeTruthy()
    confirm.mockRestore()
  })

  it('shows Art & Music for an older plan saved without it, and saves it', async () => {
    m.listPodConfigs.mockResolvedValue([child({ subjects: ['mathematics'] })])
    at('/today')
    await screen.findByRole('button', { name: 'Remove Mathematics' })
    expect(screen.queryByRole('button', { name: 'Remove Art & Music' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Move Art & Music up' })).toBeTruthy()
    expect(screen.queryByText('Not in the usual plan')).toBeNull()
    await click("Save today's plan")
    await waitFor(() => expect(m.saveTodayPlan).toHaveBeenCalled())
    expect(savedBody().items.map((i: { subject: string }) => i.subject)).toEqual(['mathematics', 'art_music'])
  })

  it('tells a day the server finds too long apart from a failed save', async () => {
    const real = await vi.importActual<typeof import('../services/api')>('../services/api')
    m.saveTodayPlan.mockImplementation(real.saveTodayPlan)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(
      JSON.stringify({ detail: { error: 'today_too_long', minutes: 165, max: 150 } }), { status: 422 })))
    at('/today')
    await click("Save today's plan")
    expect((await screen.findByRole('alert')).textContent)
      .toBe('A day can hold up to 2 hours 30 minutes, plus breaks. Take something out or shorten it to save.')
    vi.unstubAllGlobals()
  })

  it('keeps a typed page when a book is picked, and swaps one book for another', async () => {
    m.fetchBooks.mockResolvedValue([
      { id: 'b1', title: 'First', author: 'A. Sample', subject: 'history' },
      { id: 'b2', title: 'Second', author: 'B. Sample', subject: 'history' },
    ])
    at('/today')
    const picker = await screen.findByRole('combobox', { name: /History & Geography$/ })
    const focus = screen.getAllByLabelText('Book, page or focus (your child sees this)')[1] as HTMLInputElement
    fireEvent.change(focus, { target: { value: 'page 12' } })
    fireEvent.change(picker, { target: { value: 'b1' } })
    expect(focus.value).toBe('First by A. Sample, page 12')
    fireEvent.change(picker, { target: { value: 'b2' } })
    expect(focus.value).toBe('Second by B. Sample, page 12')
  })

  it('asks before leaving unsaved changes or removing a saved plan', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    m.listPodConfigs.mockResolvedValue([child({
      today: { date: deriveLocalDate(new Date()), child_note: 'Sample saved note',
        items: [{ kind: 'subject', subject: 'art_music', focus: '', minutes: 15 }] },
    })])
    at('/today')
    await click('Use the usual plan today')
    expect(m.clearTodayPlan).not.toHaveBeenCalled()
    fireEvent.change(screen.getByDisplayValue('Sample saved note'), { target: { value: 'Changed' } })
    fireEvent.click(screen.getByRole('link', { name: 'Back to Setup' }))
    expect(screen.getByDisplayValue('Changed')).toBeTruthy()
    expect(confirm).toHaveBeenCalledTimes(2)
    confirm.mockRestore()
  })

  it.each([
    [new ParentalConsentRequiredError(), 'Open Setup and agree to the privacy notice first.'],
    [new CollectionPausedError(), "Collection is paused for Sample Ada, so this wasn't saved."],
    [new Error('offline'), "That didn't save. Check the connection and try again."],
  ])('says why a save failed (%#)', async (error, message) => {
    m.saveTodayPlan.mockRejectedValue(error)
    at('/today')
    await click("Save today's plan")
    expect((await screen.findByRole('alert')).textContent).toBe(message)
    expect(screen.queryByRole('button', { name: 'Start on this screen' })).toBeNull()
  })

  it('starts the lesson on this screen with the saved plan', async () => {
    m.fetchStudentConfig.mockImplementation(async () => ({ ...child(), today: savedBody() }))
    at('/today')
    await click('Move History & Geography up')
    await click("Save today's plan")
    await click('Start on this screen')
    await screen.findByText('lesson screen')
    const state = useSessionStore.getState()
    expect(state.currentSubject).toBe('history')
    expect(state.sessionConfig?.subjects).toEqual(['history', 'mathematics', 'art_music'])
    expect(state.sessionStartedAt).toBeTruthy()
  })

  it('names in its privacy line everything the child can see', async () => {
    at('/today')
    const line = await screen.findByText(/^Your child can see/)
    for (const word of ['note', 'book or focus lines', 'activities', 'unit', 'faith focus']) {
      expect(line.textContent).toContain(word)
    }
  })
})

describe('getting to the Today screen', () => {
  it('Setup offers Plan today with one saved child', async () => {
    at('/setup')
    await click('Change just today')
    await screen.findByRole('heading', { name: "Today's plan" })
  })

  it("each pod card links to that child's day", async () => {
    m.listPodConfigs.mockResolvedValue([child(), child({ student_name: 'Sample Ben' })])
    act(() => useSessionStore.getState().setPodStudents([
      child(), child({ student_name: 'Sample Ben' }),
    ] as never))
    at('/pod')
    const buttons = await screen.findAllByRole('button', { name: 'Change just today' })
    fireEvent.click(buttons[1])
    expect(((await screen.findByRole('combobox', { name: 'Child' })) as HTMLSelectElement).value).toBe('Sample Ben')
  })
})
