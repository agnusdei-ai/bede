/**
 * Shakespeare recitation: Watch, Together (cue words, nothing recorded) and
 * Your turn (from memory, the count shown and missed words marked).
 */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import RecitationPractice, { cueLine } from './RecitationPractice'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const PASSAGE = {
  id: 'where_the_bee', title: 'Where the bee sucks', play: 'The Tempest', speaker: 'Ariel', act: 5, scene: 1,
  lines: 2, note: '', first_line: 93, last_line: 94,
  text: ['Where the bee sucks, there suck I:', "In a cowslip's bell I lie;"],
}
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  if (url.endsWith('/passage')) return json(PASSAGE)
  if (url.endsWith('/attempts')) {
    const body = JSON.parse(String(init!.body))
    return json({ recalled: 9, total: 13, recorded: body.phase === 'your_turn',
      lines: [[true, true, true, true, true, true, true], [true, true, false, false, false, true]] })
  }
  return json({}, 404)
})

beforeEach(() => { i18n.changeLanguage('en'); fetchMock.mockClear(); vi.stubGlobal('fetch', fetchMock) })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const posts = () => fetchMock.mock.calls.filter(([, i]) => i?.method === 'POST').map(([, i]) => JSON.parse(String(i!.body)))

describe('RecitationPractice', () => {
  it('cues every other word by its first letter, keeping punctuation', () => {
    expect(cueLine('Where the bee sucks, there suck I:', 0)).toBe('Where t__ bee s____, there s___ I:')
    expect(cueLine("In a cowslip's bell", 1)).toBe("I_ a c________ bell")
  })

  it('walks Watch, Together and Your turn, recording only Your turn', async () => {
    const onSpeak = vi.fn()
    render(<RecitationPractice token="t" studentName="Ada" onClose={() => {}} onSpeak={onSpeak} />)
    expect(await screen.findByText('Where the bee sucks, there suck I:')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: en.recitation.hear }))
    expect(onSpeak).toHaveBeenCalledWith(PASSAGE.text.join('\n'))

    fireEvent.click(screen.getByRole('button', { name: en.recitation.toTogether }))
    expect(screen.queryByText('Where the bee sucks, there suck I:')).toBeNull()
    fireEvent.change(screen.getByLabelText(en.recitation.togetherLabel), { target: { value: 'where the bee sucks' } })
    fireEvent.click(screen.getByRole('button', { name: en.recitation.check }))
    await screen.findByText(/Nothing is recorded/)

    fireEvent.click(screen.getByRole('button', { name: en.recitation.toYourTurn }))
    expect(screen.queryByTestId('recitation-text')).toBeNull()
    fireEvent.change(screen.getByLabelText(en.recitation.yourTurnLabel), { target: { value: 'where the bee sucks there suck I in a lie' } })
    fireEvent.click(screen.getByRole('button', { name: en.recitation.check }))
    await screen.findByText('You remembered 9 of the 13 words.')
    expect(screen.getAllByTestId('recitation-missed').map((n) => n.textContent)).toEqual(["cowslip's", 'bell', 'I'])
    expect(posts().map((p) => p.phase)).toEqual(['together', 'your_turn'])
    expect(posts().every((p) => p.passage_id === 'where_the_bee')).toBe(true)
  })

  it('sends one attempt id per attempt, the same on a resend, never a mode', async () => {
    render(<RecitationPractice token="t" studentName="Ada" onClose={() => {}} />)
    await screen.findByText('Where the bee sucks, there suck I:')
    fireEvent.click(screen.getByRole('button', { name: en.recitation.toTogether }))
    fireEvent.click(screen.getByRole('button', { name: en.recitation.toYourTurn }))
    fireEvent.change(screen.getByLabelText(en.recitation.yourTurnLabel), { target: { value: 'where the bee sucks' } })
    // The first send fails on the way back; pressing Check again resends the same attempt.
    fetchMock.mockImplementationOnce(async () => json({}, 500))
    fireEvent.click(screen.getByRole('button', { name: en.recitation.check }))
    await screen.findByText(en.recitation.checkFailed)
    fireEvent.click(screen.getByRole('button', { name: en.recitation.check }))
    await screen.findByText('You remembered 9 of the 13 words.')
    // A new attempt gets a new id.
    fireEvent.click(screen.getByRole('button', { name: en.recitation.tryAgain }))
    fireEvent.change(screen.getByLabelText(en.recitation.yourTurnLabel), { target: { value: 'where the bee' } })
    fireEvent.click(screen.getByRole('button', { name: en.recitation.check }))
    await waitFor(() => expect(posts()).toHaveLength(3))
    const ids = posts().map((p) => p.attempt_id)
    expect(ids[0]).toMatch(/^[A-Za-z0-9-]{8,64}$/)
    expect(ids[1]).toBe(ids[0])
    expect(ids[2]).not.toBe(ids[0])
    expect(posts().every((p) => !('mode' in p))).toBe(true)
  })

  it('without a voice there is no Hear it button', async () => {
    render(<RecitationPractice token="t" studentName="Ada" onClose={() => {}} />)
    await screen.findByText('Where the bee sucks, there suck I:')
    expect(screen.queryByRole('button', { name: en.recitation.hear })).toBeNull()
  })

  it('says so when the passage cannot be opened', async () => {
    fetchMock.mockImplementationOnce(async () => json({}, 500))
    render(<RecitationPractice token="t" studentName="Ada" onClose={() => {}} />)
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe(en.recitation.loadFailed))
  })
})
