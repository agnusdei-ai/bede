/**
 * Essay Studio's button in the lesson's top bar (owner direction 2026-11-29):
 * on every subject and every grade, so a child can always find it. Where the
 * studio is open it starts or continues an essay filed under Language Arts or
 * Living Books, whatever lesson is on screen; where it is not, it says why.
 */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import EssayStudioEntry, { essaySubjectFor } from './EssayStudioEntry'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const available = {
  available: true, reason: null, persistence: 'saved', stage_band: 'logic', active: null, suggested: 'narrative',
  exercises: [{ id: 'narrative', label: 'Narrative' }, { id: 'refutation', label: 'Refutation' }],
}
let status: unknown
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  if (url.includes('/status')) return json(status)
  if (url.endsWith('/drafts') && init?.method === 'POST') return json({ id: 'd9', version: 1 }, 201)
  return json({}, 404)
})

beforeEach(() => {
  i18n.changeLanguage('en')
  fetchMock.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  status = available
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const PLAN = ['morning_time', 'mathematics', 'language_arts', 'living_books'] as const

describe('EssayStudioEntry', () => {
  it('is in the top bar on every subject, collapsed, and asks nothing until tapped', async () => {
    render(<EssayStudioEntry token="t" studentName="Ada" subject="morning_time" plan={PLAN} onOpen={() => {}} />)
    const button = screen.getByRole('button', { name: en.essayStudio.title })
    expect(button.getAttribute('aria-expanded')).toBe('false')
    expect(screen.queryByTestId('essay-entry-panel')).toBeNull()
    await new Promise((r) => setTimeout(r, 20))
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('from another subject, starts an essay filed under Language Arts', async () => {
    const onOpen = vi.fn()
    render(<EssayStudioEntry token="t" studentName="Ada" subject="mathematics" plan={PLAN} onOpen={onOpen} />)
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.title }))
    fireEvent.click(await screen.findByRole('button', { name: en.essayStudio.cardStart }))
    await waitFor(() => expect(onOpen).toHaveBeenCalledWith('d9'))
    expect(fetchMock.mock.calls[0][0]).toContain('subject=language_arts')
    const post = fetchMock.mock.calls.find(([u, i]) => String(u).endsWith('/drafts') && i?.method === 'POST')!
    expect(JSON.parse(String(post[1]!.body))).toMatchObject({ subject: 'language_arts', prompt: '' })
  })

  it('with only Living Books in the plan, files it there', () => {
    expect(essaySubjectFor('history', ['history', 'living_books'])).toBe('living_books')
    expect(essaySubjectFor('living_books', PLAN)).toBe('living_books')
    expect(essaySubjectFor('history', ['history'])).toBeNull()
  })

  it('opening it on a writing subject starts an essay with no question set', async () => {
    const onOpen = vi.fn()
    render(<EssayStudioEntry token="t" studentName="Ada" subject="living_books" plan={PLAN} onOpen={onOpen} />)
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.title }))
    fireEvent.click(await screen.findByRole('button', { name: en.essayStudio.cardStart }))
    await waitFor(() => expect(onOpen).toHaveBeenCalledWith('d9'))
    const post = fetchMock.mock.calls.find(([u, i]) => String(u).endsWith('/drafts') && i?.method === 'POST')!
    const body = JSON.parse(String(post[1]!.body))
    expect(body).toMatchObject({ subject: 'living_books', exercise: 'narrative', prompt: '' })
  })

  it('offers to continue an unfinished draft', async () => {
    status = { ...available, active: { id: 'd1', title: 'The flood', exercise: 'narrative', stage: 'draft', status: 'active' } }
    const onOpen = vi.fn()
    render(<EssayStudioEntry token="t" studentName="Ada" subject="language_arts" plan={PLAN} onOpen={onOpen} />)
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.title }))
    fireEvent.click(await screen.findByRole('button', { name: en.essayStudio.cardContinue }))
    expect(onOpen).toHaveBeenCalledWith('d1')
  })

  const closedCases: [string, unknown, readonly string[], string][] = [
    ['a K-2 child is told it opens in grade 3',
      { ...available, available: false, reason: 'grade', exercises: [], stage_band: null }, PLAN, en.essayStudio.entryOpensInGrade3],
    ['a plan with no writing subject says where essays are written',
      { ...available, available: false, reason: 'subject', exercises: [] }, ['morning_time', 'history'], en.essayStudio.entryNeedsSubject],
    ['a status that cannot be read says to try again',
      null, PLAN, en.essayStudio.entryUnavailable],
  ]
  for (const [name, s, plan, text] of closedCases) {
    it(name, async () => {
      status = s
      if (s === null) fetchMock.mockImplementationOnce(async () => json({}, 500))
      render(<EssayStudioEntry token="t" studentName="Ada" subject="morning_time" plan={plan as never} onOpen={() => {}} />)
      fireEvent.click(screen.getByRole('button', { name: en.essayStudio.title }))
      const note = await screen.findByTestId('essay-entry-closed')
      expect(note.textContent).toContain(text)
      expect(screen.queryByRole('button', { name: en.essayStudio.cardStart })).toBeNull()
    })
  }

  // Grades 3-5 a parent has not marked ready to write (narration_first).
  const notReady = { ...available, available: false, reason: 'grade', exercises: [], stage_band: null, narration_first: true }

  it('tells a not-yet-ready writer a parent marks them ready, and starts nothing', async () => {
    status = notReady
    render(<EssayStudioEntry token="t" studentName="Ada" subject="morning_time" plan={PLAN} onOpen={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.title }))
    const note = await screen.findByTestId('essay-entry-not-ready')
    expect(note.textContent).toContain(en.essayStudio.entryNotReady)
    expect(screen.queryByRole('button', { name: en.essayStudio.entryOpenSetup })).toBeNull()
    expect(screen.queryByRole('button', { name: en.essayStudio.cardStart })).toBeNull()
  })

  it('where the caller can open Parent Setup, offers it beside the readiness sentence', async () => {
    status = notReady
    const onOpen = vi.fn(); const onOpenSetup = vi.fn()
    render(<EssayStudioEntry token="t" studentName="Ada" subject="language_arts" plan={PLAN} onOpen={onOpen} onOpenSetup={onOpenSetup} />)
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.title }))
    fireEvent.click(await screen.findByRole('button', { name: en.essayStudio.entryOpenSetup }))
    expect(onOpenSetup).toHaveBeenCalledTimes(1)
    expect(onOpen).not.toHaveBeenCalled()
    expect(fetchMock.mock.calls.some(([, i]) => i?.method === 'POST')).toBe(false)
  })

  it('the panel closes from its own close button', async () => {
    render(<EssayStudioEntry token="t" studentName="Ada" subject="language_arts" plan={PLAN} onOpen={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.title }))
    await screen.findByTestId('essay-entry-panel')
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.entryClose }))
    expect(screen.queryByTestId('essay-entry-panel')).toBeNull()
  })
})
