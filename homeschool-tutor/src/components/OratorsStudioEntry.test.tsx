/**
 * Orator's Studio's button in the lesson's top bar: where the studio is open
 * it opens it; where it is not, it says why in one sentence. And the parent's
 * Progress list shows which passages were rehearsed, and nothing more.
 */
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import OratorsStudioEntry from './OratorsStudioEntry'
import OratorsStudioHistory from './OratorsStudioHistory'
import OratorPassagesEditor from './OratorPassagesEditor'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

let status: unknown = { available: true, reason: null }
const fetchMock = vi.fn(async (url: string) => {
  const u = String(url)
  if (u.endsWith('/status')) return json(status)
  if (u.endsWith('/history')) {
    return json({ rehearsals: [{ passage_id: 'shakespeare.mercy', title: 'The quality of mercy', at: '2026-11-30T10:00:00+00:00' }] })
  }
  return json({}, 404)
})

beforeEach(() => { i18n.changeLanguage('en'); fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock) })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('OratorsStudioEntry', () => {
  it('asks nothing until tapped, then opens the studio', async () => {
    status = { available: true, reason: null }
    const onOpen = vi.fn()
    render(<OratorsStudioEntry token="t" studentName="Ada" onOpen={onOpen} />)
    expect(fetchMock).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.title }))
    fireEvent.click(await screen.findByRole('button', { name: en.oratorsStudio.open }))
    expect(onOpen).toHaveBeenCalledTimes(1)
    expect(String(fetchMock.mock.calls[0][0])).toBe('/api/orators-studio/Ada/status')
  })

  it.each([
    [{ available: false, reason: 'grade' }, en.oratorsStudio.entryOpensInGrade3],
    [{ available: false, reason: 'subject' }, en.oratorsStudio.entryNeedsSubject],
  ])('says in one sentence why it is closed', async (s, sentence) => {
    status = s
    const onOpen = vi.fn()
    render(<OratorsStudioEntry token="t" studentName="Ada" onOpen={onOpen} />)
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.title }))
    expect((await screen.findByTestId('orator-entry-closed')).textContent).toBe(sentence)
    expect(screen.queryByRole('button', { name: en.oratorsStudio.open })).toBeNull()
  })

  it('a failed check says so rather than opening', async () => {
    fetchMock.mockImplementationOnce(async () => json({}, 500))
    render(<OratorsStudioEntry token="t" studentName="Ada" onOpen={() => {}} />)
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.title }))
    expect((await screen.findByTestId('orator-entry-closed')).textContent).toBe(en.oratorsStudio.entryUnavailable)
  })

  // The lesson bar keeps two copies and hides one by its width. jsdom has no
  // layout and no ResizeObserver, so this drives a stand-in observer and the
  // box the root reports; the real narrow-to-wide change was checked in
  // Chromium (see the pull request).
  it.each(['bar', 'menu'] as const)('a %s copy closes its panel when it stops being rendered', async (variant) => {
    status = { available: true, reason: null }
    const observers: Array<() => void> = []
    vi.stubGlobal('ResizeObserver', class {
      cb: () => void
      constructor(cb: () => void) { this.cb = cb; observers.push(() => this.cb()) }
      observe() {}
      disconnect() {}
    })
    render(<OratorsStudioEntry variant={variant} token="t" studentName="Ada" onOpen={() => {}} />)
    const testId = variant === 'menu' ? 'orator-entry-menu' : 'orator-entry'
    const root = screen.getByTestId(testId)
    fireEvent.click(within(root).getAllByRole('button')[0])
    await screen.findByRole('button', { name: en.oratorsStudio.open })
    const rects = vi.spyOn(root, 'getClientRects')
    rects.mockReturnValue([{}] as unknown as DOMRectList)
    act(() => observers.forEach((f) => f()))
    expect(screen.queryByTestId(`${testId}-panel`)).not.toBeNull()
    rects.mockReturnValue([] as unknown as DOMRectList)
    act(() => observers.forEach((f) => f()))
    expect(screen.queryByTestId(`${testId}-panel`)).toBeNull()
  })
})

describe('OratorsStudioHistory', () => {
  it('lists the passage and the day, and no count, time or score', async () => {
    render(<OratorsStudioHistory token="t" studentName="Ada" />)
    const card = await screen.findByTestId('orator-history')
    await screen.findByText('The quality of mercy')
    expect(card.textContent).toContain(en.oratorsStudio.historyIntro)
    expect(card.textContent).not.toMatch(/%|score|\d+ of \d+|minute|second/i)
  })
})

describe('OratorPassagesEditor', () => {
  it('adds a passage, marks a prayer, and removes one', () => {
    const onChange = vi.fn()
    const { rerender } = render(<OratorPassagesEditor value={[]} onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.setupAdd }))
    expect(onChange).toHaveBeenLastCalledWith([{ title: '', text: '', kind: 'recitation' }])
    rerender(<OratorPassagesEditor value={[{ title: 'Creed', text: 'I believe', kind: 'recitation' }]} onChange={onChange} />)
    fireEvent.click(screen.getByLabelText(en.oratorsStudio.setupFaith))
    expect(onChange).toHaveBeenLastCalledWith([{ title: 'Creed', text: 'I believe', kind: 'prayer_or_scripture' }])
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.setupRemove }))
    expect(onChange).toHaveBeenLastCalledWith([])
  })

  it('stops at six, as the server does', () => {
    const six = Array.from({ length: 6 }, (_, i) => ({ title: `p${i}`, text: 'x', kind: 'recitation' as const }))
    render(<OratorPassagesEditor value={six} onChange={() => {}} />)
    expect(screen.queryByRole('button', { name: en.oratorsStudio.setupAdd })).toBeNull()
    expect(screen.getByText(en.oratorsStudio.setupLimit)).toBeTruthy()
  })
})
