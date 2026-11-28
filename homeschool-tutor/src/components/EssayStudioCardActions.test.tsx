/**
 * The Essay Studio card (docs/ESSAY_STUDIO.md): Continue writing when there
 * is an unfinished draft, with Start an essay behind a confirm step because
 * it replaces it; Start an essay with the suggested exercise picked
 * otherwise; nothing at all when the studio is not available.
 */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import type { EssayStudioStatus } from '../services/essayStudioApi'
import EssayStudioCardActions from './EssayStudioCardActions'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const EXERCISES = [
  { id: 'narrative', label: 'Narrative' }, { id: 'refutation', label: 'Refutation' }, { id: 'thesis', label: 'Thesis' },
]
const ACTIVE = { id: 'd9', title: 'Was Brutus right', exercise: 'refutation', stage: 'draft', status: 'active', word_count: 120, updated_at: 'now' }
let status: Partial<EssayStudioStatus>
let onCreate: (body: Record<string, unknown>) => Response
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  if (url.includes('/status')) return json({ available: true, reason: null, persistence: 'saved', stage_band: 'rhetoric', exercises: EXERCISES, active: null, ...status })
  if (init?.method === 'POST') return onCreate(JSON.parse(String(init.body)))
  return json({}, 404)
})
const posts = () => fetchMock.mock.calls.filter(([, i]) => i?.method === 'POST').map(([, i]) => JSON.parse(String(i!.body)))

beforeEach(() => {
  i18n.changeLanguage('en')
  fetchMock.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  status = {}
  onCreate = () => json({ id: 'new1' })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const card = (props: Partial<Parameters<typeof EssayStudioCardActions>[0]> = {}) => {
  const onOpen = vi.fn()
  render(<EssayStudioCardActions token="tok" studentName="Ada" subject="language_arts" prompt="Was Brutus right?" onOpen={onOpen} {...props} />)
  return onOpen
}

describe('EssayStudioCardActions', () => {
  it('asks the status route for the current subject', async () => {
    card()
    await screen.findByRole('button', { name: 'Start an essay' })
    expect(String(fetchMock.mock.calls[0][0])).toBe('/api/essay-studio/Ada/status?subject=language_arts')
  })

  it('prefers Continue writing when there is an unfinished draft, and opens it', async () => {
    status = { active: ACTIVE as never }
    const onOpen = card()
    const cont = await screen.findByRole('button', { name: 'Continue writing' })
    const buttons = screen.getAllByRole('button')
    expect(buttons[0]).toBe(cont)
    fireEvent.click(cont)
    expect(onOpen).toHaveBeenCalledWith('d9')
    expect(posts()).toHaveLength(0)
  })

  it('confirms before Start an essay replaces the unfinished draft', async () => {
    status = { active: ACTIVE as never }
    const onOpen = card()
    fireEvent.click(await screen.findByRole('button', { name: 'Start an essay' }))
    const dialog = screen.getByRole('alertdialog')
    expect(dialog.textContent).toContain('Was Brutus right')
    expect(posts()).toHaveLength(0)
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.replaceNo }))
    expect(screen.queryByRole('alertdialog')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Start an essay' }))
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.replaceYes }))
    await waitFor(() => expect(onOpen).toHaveBeenCalledWith('new1'))
    expect(posts()[0]).toMatchObject({ replace: true, subject: 'language_arts' })
  })

  it('offers Start an essay with the suggested exercise picked, and sends the time left', async () => {
    const onOpen = card({ suggestedExercise: 'thesis', timeRemainingSeconds: 640.7 })
    await screen.findByRole('button', { name: 'Start an essay' })
    expect(screen.queryByRole('button', { name: 'Continue writing' })).toBeNull()
    expect((screen.getByRole('radio', { name: 'Thesis' }) as HTMLInputElement).checked).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Start an essay' }))
    await waitFor(() => expect(onOpen).toHaveBeenCalledWith('new1'))
    expect(posts()[0]).toEqual({ subject: 'language_arts', exercise: 'thesis', prompt: 'Was Brutus right?', time_remaining_seconds: 640 })
  })

  it('says plainly when there is not enough time left', async () => {
    onCreate = () => json({ detail: { code: 'not_enough_time' } }, 409)
    const onOpen = card()
    fireEvent.click(await screen.findByRole('button', { name: 'Start an essay' }))
    expect(await screen.findByText(en.essayStudio.notEnoughTime)).toBeTruthy()
    expect(onOpen).not.toHaveBeenCalled()
  })

  it('renders nothing when Essay Studio is not available', async () => {
    status = { available: false, reason: 'grade', exercises: [] }
    const { container } = render(<EssayStudioCardActions token="tok" studentName="Ada" subject="language_arts" prompt="" onOpen={vi.fn()} />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 20))
    expect(container.innerHTML).toBe('')
  })

  it('renders nothing when the status cannot be read', async () => {
    fetchMock.mockImplementationOnce(async () => json({}, 403))
    const { container } = render(<EssayStudioCardActions token="tok" studentName="Ada" subject="language_arts" prompt="" onOpen={vi.fn()} />)
    await new Promise((r) => setTimeout(r, 20))
    expect(container.innerHTML).toBe('')
  })
})
