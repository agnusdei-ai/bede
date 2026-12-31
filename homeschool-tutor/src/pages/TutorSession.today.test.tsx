/**
 * Today's plan on the child's screen. Drives the real TutorSession, the real
 * SocraticChat, store and api against a stubbed fetch.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import { deriveLocalDate, useSessionStore } from '../store/sessionStore'
import type { SessionConfig, TodayItem } from '../types'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'
import { prepareFocusedLesson } from '../utils/focusedLesson'

vi.mock('../components/MeetBede', () => ({ default: () => null }))
vi.mock('../components/DebugOverlay', () => ({ default: () => null }))
vi.mock('../hooks/useMeetBede', () => ({ useMeetBede: () => ({ seen: true, markSeen: () => {} }) }))

import TutorSession from './TutorSession'

// These walk through an hour or more of fake time, which is slow on a busy runner.
vi.setConfig({ testTimeout: 30_000 })

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const subject = (s: string, minutes: number) => ({ kind: 'subject', subject: s, focus: '', minutes }) as TodayItem
const DEFAULT_ITEMS: TodayItem[] = [
  subject('mathematics', 25),
  { kind: 'activity', id: 'walk1', title: 'Sample walk', minutes: 15 },
  subject('history', 20),
  subject('art_music', 15),
]
let items: TodayItem[]
let extra: Partial<SessionConfig>
let held: Promise<void> | null
const served = (): SessionConfig => ({
  student_name: 'Sample Ada', grade: '1', grade_stage: 'K-2',
  subjects: ['morning_time', 'mathematics', 'history', 'art_music'], session_cap_minutes: 120,
  today: { date: deriveLocalDate(new Date()), items, child_note: 'Sample note for you.' },
  ...extra,
})
const chats: Array<Record<string, unknown>> = []
let configReads = 0
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url)
  if (u.includes('/pod/configs/')) {
    configReads += 1
    await held
    return json(served())
  }
  if (u.includes('/tutor/chat')) {
    chats.push(JSON.parse(String(init?.body)))
    return new Response('data: {"type":"text","content":"Hello."}\n\ndata: {"type":"done"}\n\n',
      { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
  }
  if (u.includes('/tutor/voice')) return json({ configured: false, where: null, available: false })
  if (u.endsWith('/tutor/summary')) return json({ summary: 'Sample summary.' })
  return json({}, 404)
})

const store = () => useSessionStore.getState()
const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
/** `touched`: someone is using the screen, so a break's inactivity sign-out
 *  stays out of the way. */
const minutes = async (n: number, touched = true) => {
  // Small steps, so React redraws between them as it would live.
  for (let i = 0; i < n * 4; i++) {
    if (touched) fireEvent.pointerDown(window)
    await tick(15_000)
  }
}

function renderSession(path = '/session') {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/session" element={<TutorSession />} />
        <Route path="/" element={<div>signed out</div>} />
      </Routes>
    </MemoryRouter>,
  )
}

/** A signed-in child whose saved config has no plan yet: it is fetched. */
async function begin(role: 'child' | 'parent' = 'child') {
  useSessionStore.setState({ token: 'tok', role, sessionConfig: { ...served(), today: null } })
  renderSession()
  await tick(100)
}

const closeDrawer = () => fireEvent.click(screen.getByRole('button', { name: en.moreMenu.close }))
const say = async (text: string) => {
  const box = document.querySelector<HTMLTextAreaElement>('textarea, input[type="text"]')!
  fireEvent.change(box, { target: { value: text } })
  fireEvent.keyDown(box, { key: 'Enter', code: 'Enter' })
  await tick(200)
  return chats.at(-1)!
}

/** What a page reload keeps: sessionStorage, and nothing in memory. */
async function reload() {
  cleanup()
  const kept = sessionStorage.getItem('agnus-dei-session')!
  useSessionStore.setState(useSessionStore.getInitialState(), true)
  sessionStorage.setItem('agnus-dei-session', kept)
  await act(async () => { await useSessionStore.persist.rehydrate() })
  chats.length = 0
  renderSession()
  await tick(100)
}

const place = () => ({
  subject: store().currentSubject, completed: store().subjectsCompleted,
  started: store().sessionStartedAt?.getTime(), id: store().sessionId,
})

beforeEach(async () => {
  await i18n.changeLanguage('en')
  vi.useFakeTimers({ shouldAdvanceTime: true })
  vi.setSystemTime(new Date(2026, 11, 31, 9, 0, 0))
  vi.stubGlobal('fetch', fetchMock)
  fetchMock.mockClear()
  resetVoiceGateForTests()
  sessionStorage.clear()
  localStorage.clear()
  useSessionStore.setState(useSessionStore.getInitialState(), true)
  items = DEFAULT_ITEMS
  extra = {}
  held = null
  chats.length = 0
  configReads = 0
  Element.prototype.scrollIntoView = vi.fn()
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); sessionStorage.clear() })

describe("starting a day with today's plan", () => {
  it('asks Bede for nothing until the plan is read, then opens the list', async () => {
    let release = () => {}
    held = new Promise<void>((r) => { release = r })
    await begin()
    await tick(1000)
    expect(chats).toHaveLength(0)
    expect(screen.getByText(en.tutorSession.loadingSession)).toBeTruthy()
    release()
    await tick(200)
    expect(chats[0].current_subject).toBe('mathematics')
    expect(screen.getByText('Sample note for you.')).toBeTruthy()
    expect(screen.getByText('Sample walk')).toBeTruthy()
  })

  it('goes ahead with the usual plan when the read takes too long', async () => {
    held = new Promise<void>(() => {})
    await begin()
    await tick(4500)
    expect(store().currentSubject).toBe('morning_time')
    expect(chats).toHaveLength(1)
  })

  it('keeps the current subject when a newer plan changes the order', async () => {
    await begin()
    closeDrawer()
    items = [subject('history', 20), subject('art_music', 15), subject('mathematics', 25)]
    fireEvent.click(screen.getByRole('button', { name: /Mathematics/ }))
    await tick(200)
    expect(store().sessionConfig?.subjects).toEqual(['history', 'art_music', 'mathematics'])
    expect(store().currentSubject).toBe('mathematics')
    expect(store().currentSubjectIndex).toBe(2)
  })

  it('leaves a focused lesson as it is', async () => {
    const focused = prepareFocusedLesson(served(), 'mathematics', '')!
    useSessionStore.setState({ token: 'tok', role: 'parent', sessionConfig: focused })
    renderSession()
    await tick(200)
    fireEvent.click(screen.getByRole('button', { name: /Mathematics/ }))
    await tick(200)
    expect(configReads).toBe(0)
    expect(store().sessionConfig?.subjects).toEqual(['mathematics'])
  })
})

describe("time on an item of today's plan", () => {
  it('honours a 25-minute item for a young child and never moves on by itself', async () => {
    await begin()
    closeDrawer()
    await minutes(21)
    expect(screen.queryByTestId('move-on')).toBeNull()
    expect((await say('I am still working')).time_remaining_seconds).toBeGreaterThan(180)
    await minutes(5)
    // The 20-minute pause offer is showing, and it comes first.
    fireEvent.click(screen.getByRole('button', { name: en.tutorSession.breakSuggestionKeepGoing }))
    const banner = screen.getByTestId('move-on')
    expect(banner.textContent).toContain('Next on your list: Sample walk')
    // The classes a real browser needs (jsdom lays nothing out): the chat and
    // the row share one measured box, and in a small one the words hide, the
    // buttons get short words and the chat's extra cards step aside.
    const SMALL = '[@container_lesson_(max-width:30rem)_or_(max-height:44rem)]'
    const box = screen.getByTestId('lesson-box')
    expect(box.className).toContain('[container-type:size] [container-name:lesson]')
    expect(box.contains(banner)).toBe(true)
    expect(box.contains(document.querySelector('[data-chat-messages]'))).toBe(true)
    const next = screen.getByRole('button', { name: en.today.moveOnNext })
    expect(next.textContent).toContain(en.today.moveOnNextShort)
    expect(next.firstElementChild!.className).toBe(`${SMALL}:hidden`)
    expect(next.lastElementChild!.className).toBe(`hidden ${SMALL}:inline`)
    expect(screen.getByRole('status', { name: '' }).className).toContain(`${SMALL}:sr-only`)
    // Hidden, never removed: a half-typed practice answer survives.
    const asides = screen.getAllByTestId('chat-aside')
    for (const card of asides) expect(card.className).toBe(`contents ${SMALL}:hidden`)
    expect(document.querySelector('[data-chat-messages]')!.parentElement!.className)
      .toContain('(max-width:16rem)_or_(max-height:20rem)]:!py-[4px]')
    expect((await say('one more thought')).time_remaining_seconds).toBe(0)
    await minutes(11)
    expect(store().currentSubject).toBe('mathematics')
    expect(store().subjectsCompleted).toEqual([])
    // The 40-minute offer may be on screen instead of the banner.
    const wave = screen.queryByRole('button', { name: en.tutorSession.breakSuggestionKeepGoing })
    if (wave) fireEvent.click(wave)
    fireEvent.click(screen.getByRole('button', { name: en.today.moveOnStay }))
    expect(screen.queryByTestId('move-on')).toBeNull()
    expect((await say('thank you')).time_remaining_seconds).toBeGreaterThan(0)
    await minutes(3)
    expect(screen.queryByTestId('move-on')).toBeNull()
  })

  it('hides the recitation row in a small box while the move-on row is up', async () => {
    items = [subject('art_music', 5), subject('mathematics', 15)]
    await begin()
    closeDrawer()
    const row = () => screen.getByTestId('recitation-entry').className
    expect(row()).not.toContain(':hidden')
    await minutes(6)
    expect(row()).toContain('[@container_lesson_(max-width:30rem)_or_(max-height:44rem)]:hidden')
    fireEvent.click(screen.getByRole('button', { name: en.today.moveOnStay }))
    expect(row()).not.toContain(':hidden')
  })

  it('moves on when the child chooses to', async () => {
    items = [subject('mathematics', 5), subject('art_music', 15)]
    await begin()
    closeDrawer()
    await minutes(6)
    fireEvent.click(screen.getByRole('button', { name: en.today.moveOnNext }))
    await tick(200)
    expect(store().currentSubject).toBe('art_music')
    expect(store().itemSpentMs).toBeLessThan(10_000)
  })

  it('does not count a pause', async () => {
    await begin()
    closeDrawer()
    await minutes(2)
    fireEvent.click(screen.getByRole('button', { name: en.chat.pauseLesson }))
    const before = store().itemSpentMs
    await minutes(10)
    expect(store().itemSpentMs - before).toBeLessThanOrEqual(5000)
    expect(before).toBeGreaterThan(100_000)
  })

  it('does not count a break the child chose', async () => {
    await begin()
    closeDrawer()
    await minutes(21)
    fireEvent.click(screen.getByRole('button', { name: en.tutorSession.breakSuggestionTake }))
    await tick(6000)
    const before = store().itemSpentMs
    // Under the 5-minute break-inactivity sign-out.
    await minutes(4)
    expect(store().token).toBe('tok')
    expect(before).toBeGreaterThan(0)
    expect(store().itemSpentMs - before).toBeGreaterThanOrEqual(0)
    expect(store().itemSpentMs - before).toBeLessThanOrEqual(5000)
  })

  it('does not count an eye rest', async () => {
    extra = { screen_time_limit_minutes: 10 }
    items = [subject('mathematics', 60), subject('art_music', 15)]
    await begin()
    closeDrawer()
    await minutes(10.5)
    expect(screen.getByText(en.tutorSession.eyeRestBreakTitle)).toBeTruthy()
    const before = store().itemSpentMs
    await minutes(4)
    expect(store().token).toBe('tok')
    expect(before).toBeGreaterThan(0)
    expect(store().itemSpentMs - before).toBeGreaterThanOrEqual(0)
    expect(store().itemSpentMs - before).toBeLessThanOrEqual(5000)
  })
})

async function partWay() {
  await begin()
  closeDrawer()
  act(() => store().nextSubject())
  await tick(200)
  await minutes(3)
  return place()
}

describe("keeping a child's place", () => {
  it('survives a reload, with the item time and the focus clock', async () => {
    const before = await partWay()
    const spent = store().itemSpentMs
    await reload()
    expect(place()).toEqual(before)
    expect(Math.abs(store().itemSpentMs - spent)).toBeLessThanOrEqual(5000)
    const clock = screen.getByRole('timer').textContent!
    expect(Number(clock.split(':')[0])).toBeGreaterThanOrEqual(2)
    expect(store().displayMessages[0].content).toBe('Welcome back, Sample Ada. We\'re on History & Geography. 🌿')
    // The list was shown once already.
    expect(screen.queryByText('Sample note for you.')).toBeNull()
  })

  it('survives the break-inactivity sign-out', async () => {
    const before = await partWay()
    await minutes(65, false)
    expect(screen.getByText('signed out')).toBeTruthy()
    expect(store().token).toBeNull()
    cleanup()
    useSessionStore.setState({ token: 'tok2', role: 'child' })
    renderSession('/session?student=Sample%20Ada')
    await tick(200)
    expect(place()).toEqual(before)
  })

  it('is forgotten when someone presses Log out', async () => {
    const before = await partWay()
    fireEvent.click(screen.getByRole('button', { name: en.tutorSession.more }))
    fireEvent.click(screen.getByRole('button', { name: en.tutorSession.logoutTooltip }))
    expect(store().savedPlace).toBeNull()
    expect(sessionStorage.getItem('bede-today-clock')).toBeNull()
    cleanup()
    useSessionStore.setState({ token: 'tok2', role: 'child' })
    renderSession('/session?student=Sample%20Ada')
    await tick(200)
    expect(store().currentSubject).toBe('mathematics')
    expect(store().subjectsCompleted).toEqual([])
    expect(store().sessionId).not.toBe(before.id)
  })

  it("is forgotten when the parent is done with the summary", async () => {
    await begin('parent')
    closeDrawer()
    fireEvent.click(screen.getByRole('button', { name: en.tutorSession.more }))
    fireEvent.click(screen.getByRole('button', { name: en.tutorSession.endSessionTooltip }))
    await tick(200)
    fireEvent.click(screen.getByRole('button', { name: en.tutorSession.doneReturnHome }))
    expect(store().savedPlace).toBeNull()
  })

  it('is not used past the time limit', async () => {
    const before = await partWay()
    vi.setSystemTime(Date.now() + 121 * 60_000)
    await reload()
    expect(store().sessionId).not.toBe(before.id)
    expect(store().currentSubject).toBe('mathematics')
  })

  it("is not used for another child", async () => {
    await partWay()
    extra = { student_name: 'Sample Ben' }
    act(() => store().logout())
    cleanup()
    useSessionStore.setState({ token: 'tok2', role: 'child' })
    renderSession('/session?student=Sample%20Ben')
    await tick(200)
    expect(store().subjectsCompleted).toEqual([])
  })

  it('opens nothing for a finished day brought back', async () => {
    items = [subject('art_music', 15)]
    await begin()
    closeDrawer()
    act(() => store().nextSubject())
    await tick(200)
    await reload()
    expect(store().subjectsCompleted).toEqual(['art_music'])
    expect(chats).toHaveLength(0)
  })

  it('opens nothing under a break screen, and opens once the break ends', async () => {
    await partWay()
    await minutes(58)
    expect(store().subjectsCompleted).toEqual(['mathematics'])
    await reload()
    expect(chats).toHaveLength(0)
    await minutes(12)
    expect(chats.filter((c) => c.child_message === '[START]').map((c) => c.current_subject)).toEqual(['history'])
  })

  it('does not count the time a tablet slept', async () => {
    await partWay()
    const before = store().itemSpentMs
    vi.setSystemTime(Date.now() + 30 * 60_000)
    await tick(5000)
    expect(store().itemSpentMs - before).toBeLessThanOrEqual(10_000)
  })

  it('starts on an open subject when the saved one is finished', async () => {
    await partWay()
    act(() => useSessionStore.setState({ subjectsCompleted: ['mathematics', 'history'] }))
    await tick(100)
    await reload()
    expect(store().currentSubject).toBe('art_music')
    expect(chats.map((c) => c.current_subject)).toEqual(['art_music'])
  })

  it('does not reopen a subject the parent removed', async () => {
    await partWay()
    act(() => store().logout())
    cleanup()
    items = [subject('mathematics', 25), subject('art_music', 15)]
    useSessionStore.setState({ token: 'tok2', role: 'child' })
    renderSession('/session?student=Sample%20Ada')
    await tick(200)
    expect(store().currentSubject).toBe('art_music')
    expect(store().subjectsCompleted).toEqual(['mathematics'])
  })

  it('says a finished day is finished', async () => {
    items = [subject('art_music', 15)]
    await begin()
    closeDrawer()
    act(() => store().nextSubject())
    await tick(200)
    await reload()
    expect(store().displayMessages[0].content).toBe("Welcome back, Sample Ada. You've finished for today. 🌿")
  })

  it('shows the list when the day ends with an activity still on it', async () => {
    items = [subject('art_music', 5), { kind: 'activity', id: 'walk1', title: 'Sample walk', minutes: 15 }]
    await begin()
    closeDrawer()
    await minutes(6)
    fireEvent.click(screen.getByRole('button', { name: en.today.moveOnFinish }))
    await tick(200)
    expect(screen.getByRole('checkbox', { name: /Sample walk/ })).toBeTruthy()
  })
})

