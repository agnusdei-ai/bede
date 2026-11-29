/**
 * The student's own entry to Essay Studio (owner direction 2026-11-29):
 * shown only where and when the server says the studio is available, one
 * quiet button, and it opens the studio the same way Bede's card does.
 */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import EssayStudioEntry from './EssayStudioEntry'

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

describe('EssayStudioEntry', () => {
  it('asks nothing and shows nothing outside Language Arts and Living Books', async () => {
    render(<EssayStudioEntry token="t" studentName="Ada" subject="mathematics" onOpen={() => {}} />)
    await new Promise((r) => setTimeout(r, 20))
    expect(screen.queryByTestId('essay-entry')).toBeNull()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('shows nothing when the server says the studio is not available', async () => {
    status = { ...available, available: false, reason: 'grade', exercises: [] }
    render(<EssayStudioEntry token="t" studentName="Ada" subject="language_arts" onOpen={() => {}} />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 20))
    expect(screen.queryByTestId('essay-entry')).toBeNull()
  })

  it('is one collapsed button, and opening it starts an essay with no question set', async () => {
    const onOpen = vi.fn()
    render(<EssayStudioEntry token="t" studentName="Ada" subject="living_books" onOpen={onOpen} />)
    const button = await screen.findByRole('button', { name: en.essayStudio.title })
    expect(button.getAttribute('aria-expanded')).toBe('false')
    expect(screen.queryByTestId('essay-entry-panel')).toBeNull()
    fireEvent.click(button)
    fireEvent.click(await screen.findByRole('button', { name: en.essayStudio.cardStart }))
    await waitFor(() => expect(onOpen).toHaveBeenCalledWith('d9'))
    const post = fetchMock.mock.calls.find(([u, i]) => String(u).endsWith('/drafts') && i?.method === 'POST')!
    const body = JSON.parse(String(post[1]!.body))
    expect(body).toMatchObject({ subject: 'living_books', exercise: 'narrative', prompt: '' })
  })

  it('offers to continue an unfinished draft', async () => {
    status = { ...available, active: { id: 'd1', title: 'The flood', exercise: 'narrative', stage: 'draft', status: 'active' } }
    const onOpen = vi.fn()
    render(<EssayStudioEntry token="t" studentName="Ada" subject="language_arts" onOpen={onOpen} />)
    fireEvent.click(await screen.findByRole('button', { name: en.essayStudio.title }))
    fireEvent.click(await screen.findByRole('button', { name: en.essayStudio.cardContinue }))
    expect(onOpen).toHaveBeenCalledWith('d1')
  })

  // Grades 3-5 a parent has not marked ready to write (narration_first).
  const notReady = { ...available, available: false, reason: 'grade', exercises: [], stage_band: null, narration_first: true }

  it('shows a not-yet-ready writer nothing in the household app', async () => {
    status = notReady
    render(<EssayStudioEntry token="t" studentName="Ada" subject="language_arts" onOpen={() => {}} />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 20))
    expect(screen.queryByTestId('essay-entry')).toBeNull()
  })

  it('in the demo, tells a not-yet-ready writer a parent marks them ready, and opens Parent Setup', async () => {
    status = notReady
    const onOpen = vi.fn(); const onOpenSetup = vi.fn()
    render(<EssayStudioEntry token="t" studentName="Ada" subject="language_arts" onOpen={onOpen} onOpenSetup={onOpenSetup} />)
    fireEvent.click(await screen.findByRole('button', { name: en.essayStudio.title }))
    const note = await screen.findByTestId('essay-entry-not-ready')
    expect(note.textContent).toContain(en.essayStudio.entryNotReady)
    expect(screen.queryByRole('button', { name: en.essayStudio.cardStart })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.entryOpenSetup }))
    expect(onOpenSetup).toHaveBeenCalledTimes(1)
    expect(onOpen).not.toHaveBeenCalled()
    expect(fetchMock.mock.calls.some(([, i]) => i?.method === 'POST')).toBe(false)
  })

  it('in the demo, still shows nothing to a grade the studio does not serve', async () => {
    status = { ...notReady, narration_first: false }
    render(<EssayStudioEntry token="t" studentName="Ada" subject="language_arts" onOpen={() => {}} onOpenSetup={() => {}} />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 20))
    expect(screen.queryByTestId('essay-entry')).toBeNull()
  })
})
