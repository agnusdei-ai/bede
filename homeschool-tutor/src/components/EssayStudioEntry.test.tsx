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
})
