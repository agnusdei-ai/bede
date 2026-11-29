import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import SavedConversations from './SavedConversations'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

let listBody: unknown
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  if (init?.method === 'DELETE') return json({ deleted: 1 })
  if (/\/transcripts\/Ada\/\d+$/.test(url)) {
    return json({ id: 7, student_name: 'Ada', subjects: ['history'], duration_minutes: 10, saved_at: '',
      expires_on: '2027-02-27', messages: [
        { role: 'assistant', content: 'What did you notice?', timestamp: '' },
        { role: 'user', content: 'Seven hills', timestamp: '' },
      ] })
  }
  return json(listBody)
})

beforeEach(() => {
  i18n.changeLanguage('en')
  vi.stubGlobal('fetch', fetchMock)
  fetchMock.mockClear()
  vi.spyOn(window, 'confirm').mockReturnValue(true)
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

const one = { id: 7, session_date: '2026-11-29T10:00:00Z', subjects: ['history'], duration_minutes: 10, message_count: 2, expires_on: '2027-02-27' }

describe('SavedConversations', () => {
  it('is absent for a child with saving off and nothing saved', async () => {
    listBody = { transcripts: [], retention_days: 90, saving_on: false }
    const { container } = render(<SavedConversations token="t" studentName="Ada" />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(container.innerHTML).toBe('')
  })

  it('lists, reads, and deletes one and all', async () => {
    listBody = { transcripts: [one], retention_days: 90, saving_on: true }
    render(<SavedConversations token="t" studentName="Ada" />)
    fireEvent.click(await screen.findByRole('button', { name: en.savedConversations.read }))
    expect(await screen.findByText('Seven hills')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: en.savedConversations.delete }))
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, i]) => String(u).endsWith('/transcripts/Ada/7') && i?.method === 'DELETE')).toBe(true))

    fireEvent.click(await screen.findByRole('button', { name: en.savedConversations.deleteAll }))
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, i]) => String(u).endsWith('/transcripts/Ada') && i?.method === 'DELETE')).toBe(true))
  })

  it('says saving is off while old conversations remain', async () => {
    listBody = { transcripts: [one], retention_days: 90, saving_on: false }
    render(<SavedConversations token="t" studentName="Ada" />)
    expect(await screen.findByText(i18n.t('savedConversations.offWithSaved', { student: 'Ada' }))).toBeTruthy()
  })

  it('has every label in both languages', () => {
    expect(Object.keys(es.savedConversations).sort()).toEqual(Object.keys(en.savedConversations).sort())
    for (const key of ['saveLessonConversations', 'saveLessonConversationsHint']) {
      expect((en.parentSetup as Record<string, string>)[key]).toBeTruthy()
      expect((es.parentSetup as Record<string, string>)[key]).toBeTruthy()
    }
  })
})
