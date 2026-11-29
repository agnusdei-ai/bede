/**
 * The formation card shows days and catalog items, in the server's order,
 * and nothing about the child (services/formation_record.py).
 */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import FormationRecord, { groupItems } from './FormationRecord'
import type { FormationRecord as FormationRecordData } from '../services/api'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  i18n.changeLanguage('en')
})

function record(overrides: Partial<FormationRecordData> = {}): FormationRecordData {
  return {
    since_days: 30,
    subjects: [
      // Deliberately fewer days first: the card must keep this order.
      { subject: 'morning_time', label: 'Morning Time', days_held: 3, dates: ['2026-11-12', '2026-11-11', '2026-11-10'] },
      { subject: 'latin', label: 'Latin', days_held: 12, dates: ['2026-11-12'] },
    ],
    items: [
      { date: '2026-11-12', subject: 'morning_time', kind: 'poem', title: 'The Tyger, by William Blake' },
      { date: '2026-11-11', subject: 'morning_time', kind: 'poem', title: 'The Tyger, by William Blake' },
      { date: '2026-11-10', subject: 'morning_time', kind: 'opening_prayer', title: 'Prayer Before Study' },
    ],
    note: 'x',
    ...overrides,
  }
}

function mockFetch(body: FormationRecordData | null, ok = true) {
  const fetchMock = vi.fn().mockResolvedValue({ ok, json: async () => body })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

describe('FormationRecord', () => {
  it('calls the real parent route for this student', async () => {
    const fetchMock = mockFetch(record())
    render(<FormationRecord token="tok" studentName="Emma Rose" />)
    await screen.findByTestId('formation-record')
    expect(fetchMock.mock.calls[0][0]).toContain('/diagnostic/Emma%20Rose/formation?days=30')
  })

  it('names the days each part was in the lesson, in the server order', async () => {
    mockFetch(record())
    render(<FormationRecord token="tok" studentName="Emma" />)
    const card = await screen.findByTestId('formation-record')
    const text = card.textContent ?? ''
    expect(text).toContain('Morning Time: in the lesson on 3 days')
    expect(text).toContain('Latin & Christian Foundations: in the lesson on 12 days')
    expect(text.indexOf('Morning Time: in the lesson')).toBeLessThan(text.indexOf('Latin & Christian Foundations: in the lesson'))
  })

  it('gathers an item shown on several days onto one line', () => {
    const groups = groupItems(record().items)
    expect(groups.map((g) => [g.kind, g.dates.length])).toEqual([['poem', 2], ['opening_prayer', 1]])
  })

  it('says nothing about the child, in either language', async () => {
    for (const lng of ['en', 'es']) {
      await i18n.changeLanguage(lng)
      mockFetch(record())
      render(<FormationRecord token="tok" studentName="Emma" />)
      const text = ((await screen.findByTestId('formation-record')).textContent ?? '').toLowerCase()
      for (const word of ['score', 'streak', 'goal', 'engag', 'particip', 'prayed', 'minutes', 'rank', '%']) {
        expect(text).not.toContain(word)
      }
      cleanup()
    }
  })

  it('shows an empty line rather than zeros when nothing is recorded', async () => {
    mockFetch(record({ subjects: [], items: [] }))
    render(<FormationRecord token="tok" studentName="Emma" />)
    const card = await screen.findByTestId('formation-record')
    expect(card.textContent).toContain('Nothing recorded yet for Emma')
    expect(card.textContent).not.toMatch(/\b0\b/)
  })

  it('renders nothing when the route fails', async () => {
    const fetchMock = mockFetch(null, false)
    const { container } = render(<FormationRecord token="tok" studentName="Emma" />)
    await waitFor(() => expect(fetchMock).toHaveBeenCalled())
    expect(container.querySelector('[data-testid="formation-record"]')).toBeNull()
  })
})
