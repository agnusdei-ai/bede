/**
 * The parent's approval of Bede's readings and the Archive-first card
 * (docs/ESSAY_STUDIO.md, "Approval" and "Archive and Delete"): the student's
 * own words beside each part; accept, edit (sends only what changed is
 * recorded server-side) or reject; Archive as the usual action, Delete only
 * inside the archived list and only after a confirm; the support override.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import EssayStudioParentCard from './EssayStudioParentCard'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const proposal = {
  id: 'p1', draft_id: 'd1', status: 'pending', created_at: 'now', title: 'The fox', exercise_label: 'Write your own fable (fable)',
  text: 'A fox wanted the grapes. He jumped and jumped.',
  proposal: { parts: [{ part: 'beginning', quote: 'He jumped and jumped', observation: 'The fox tries hard.' }],
    ratings: { completeness: 'secure', sequence: 'secure', detail: 'developing', language_quality: 'secure' }, secure: true, support: 'guided',
    band: 'grammar', exercise: 'fable' },
  decision: null,
}
const supportView = {
  band: 'grammar', rung: 0, inferred_rung: 0, support: 'modeled', inferred_support: 'modeled', override: null,
  offered: ['fable'], can_override: true,
  ladder: [{ index: 0, band: 'grammar', exercise: 'fable', label: 'Write your own fable (fable)', secure: false },
           { index: 1, band: 'grammar', exercise: 'narrative', label: 'Write a story (narrative)', secure: false }],
}
let drafts: unknown[]
let proposals: unknown[]
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const method = init?.method ?? 'GET'
  if (url.endsWith('/drafts') && method === 'GET') return json({ drafts, persistence: 'saved' })
  if (url.endsWith('/proposals')) return json({ proposals })
  if (url.endsWith('/support') && method === 'GET') return json(supportView)
  if (url.endsWith('/support') && method === 'PUT') return json({ ...supportView, override: JSON.parse(String(init!.body)) })
  if (url.endsWith('/decision')) { proposals = []; return json({ id: 'p1', status: 'approved' }) }
  if (url.endsWith('/archive')) return json({ id: 'd1', status: 'archived' })
  if (url.endsWith('/restore')) return json({ id: 'd1', status: 'finished' })
  if (method === 'DELETE') return new Response(null, { status: 204 })
  return json({}, 404)
})
const calls = (suffix: string) => fetchMock.mock.calls.filter(([u]) => String(u).endsWith(suffix))

beforeEach(() => {
  i18n.changeLanguage('en')
  fetchMock.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  drafts = [{ id: 'd1', title: 'The fox', exercise: 'fable', stage: 'reflect', status: 'finished', word_count: 9,
              updated_at: '2026-11-28T10:00:00Z', pasted_chars: 0 }]
  proposals = [proposal]
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const show = async () => {
  render(<EssayStudioParentCard token="tok" studentName="Gil" />)
  return screen.findByTestId('essay-proposal')
}

describe('approval', () => {
  it('shows the student\'s own words beside each part', async () => {
    const card = await show()
    expect(within(card).getByTestId('essay-proposal-text').textContent).toBe(proposal.text)
    expect(within(card).getByTestId('essay-proposal-part').textContent).toContain('He jumped and jumped')
    expect(within(card).getByText(en.essayStudio.approval.ratingsHint)).toBeTruthy()
  })

  it('accepts as proposed', async () => {
    const card = await show()
    fireEvent.click(within(card).getByRole('button', { name: en.essayStudio.approval.accept }))
    await waitFor(() => expect(calls('/decision').length).toBe(1))
    const body = JSON.parse(String(calls('/decision')[0][1]!.body))
    expect(body.action).toBe('accept')
    expect(typeof body.time_zone).toBe('string')
  })

  it('sends an edit when the parent changes a rating', async () => {
    const card = await show()
    fireEvent.change(within(card).getByLabelText(en.essayStudio.approval.domain.detail), { target: { value: 'not_yet' } })
    fireEvent.click(within(card).getByRole('button', { name: en.essayStudio.approval.saveEdits }))
    await waitFor(() => expect(calls('/decision').length).toBe(1))
    const body = JSON.parse(String(calls('/decision')[0][1]!.body))
    expect(body.action).toBe('edit')
    expect(body.ratings.detail).toBe('not_yet')
  })

  it('rejects', async () => {
    const card = await show()
    fireEvent.click(within(card).getByRole('button', { name: en.essayStudio.approval.reject }))
    await waitFor(() => expect(calls('/decision').length).toBe(1))
    expect(JSON.parse(String(calls('/decision')[0][1]!.body)).action).toBe('reject')
  })

  it('lets the parent override the support level', async () => {
    await show()
    const select = await screen.findByLabelText(en.essayStudio.approval.overrideSupport)
    fireEvent.change(select, { target: { value: 'independent' } })
    await waitFor(() => expect(calls('/support').some(([, i]) => i?.method === 'PUT')).toBe(true))
    const put = calls('/support').find(([, i]) => i?.method === 'PUT')!
    expect(JSON.parse(String(put[1]!.body)).support).toBe('independent')
  })
})

describe('words, not numbers', () => {
  it('shows each rating as a word and never a 1-5 number', async () => {
    const card = await show()
    const selects = within(card).getAllByRole('combobox').slice(0, 4) as HTMLSelectElement[]
    for (const sel of selects) {
      const options = [...sel.options].map((o) => o.textContent)
      expect(options).toEqual([en.essayStudio.approval.rating.not_yet, en.essayStudio.approval.rating.developing,
        en.essayStudio.approval.rating.secure])
    }
    expect(card.textContent).not.toMatch(/\b[1-5]\b/)
  })
})

describe('archive and delete', () => {
  it('offers Archive, not Delete, on an ordinary essay', async () => {
    await show()
    const row = screen.getAllByTestId('essay-parent-row')[0]
    expect(within(row).getByRole('button', { name: en.essayStudio.archive })).toBeTruthy()
    expect(within(row).queryByRole('button', { name: en.essayStudio.delete })).toBeNull()
    fireEvent.click(within(row).getByRole('button', { name: en.essayStudio.archive }))
    await waitFor(() => expect(calls('/archive').length).toBe(1))
    await screen.findByTestId('essay-archived')
  })

  it('deletes only from the archived list, after a confirm', async () => {
    drafts = [{ ...(drafts[0] as object), status: 'archived' }]
    proposals = []
    render(<EssayStudioParentCard token="tok" studentName="Gil" />)
    const archived = await screen.findByTestId('essay-archived')
    fireEvent.click(within(archived).getByRole('button', { name: en.essayStudio.delete }))
    expect(fetchMock.mock.calls.some(([, i]) => i?.method === 'DELETE')).toBe(false)
    fireEvent.click(within(archived).getByRole('button', { name: en.essayStudio.deleteYes }))
    await waitFor(() => expect(fetchMock.mock.calls.some(([, i]) => i?.method === 'DELETE')).toBe(true))
  })
})

describe('the record of what the parent approved (refinement R4)', () => {
  const decided = {
    ...proposal, id: 'p2', status: 'edited',
    decision: {
      status: 'edited', by_role: 'parent', decided_at: '2026-11-28T15:00:00Z', day: '2026-11-28',
      final: { ratings: { completeness: 'secure', detail: 'not_yet' }, secure: true, support: 'guided' },
      edits: { 'ratings.detail': { proposed: 'developing', chosen: 'not_yet' } },
      counted: true, applied: { composition: true, argument: false },
    },
  }

  it('shows the date, the final words, each change, and whether it counted', async () => {
    proposals = [decided]
    render(<EssayStudioParentCard token="tok" studentName="Gil" />)
    const entry = await screen.findByTestId('essay-decided-entry')
    const text = entry.textContent ?? ''
    const a = en.essayStudio.approval
    expect(text).toContain(`${a.domain.detail}: ${a.rating.not_yet}`)
    expect(text).toContain(`${a.domain.completeness}: ${a.rating.secure}`)
    expect(text).toContain(`${a.domain.detail}: Bede suggested ${a.rating.developing}, you chose ${a.rating.not_yet}`)
    expect(text).toContain(a.counted)
    expect(text).toContain(new Date(decided.decision.decided_at).toLocaleDateString('en'))
    expect(screen.getByText(a.recordIntro)).toBeTruthy()
  })

  it('never shows a number for a rating', async () => {
    proposals = [decided]
    render(<EssayStudioParentCard token="tok" studentName="Gil" />)
    const entry = await screen.findByTestId('essay-decided-entry')
    const withoutDate = (entry.textContent ?? '').replace(new Date(decided.decision.decided_at).toLocaleDateString('en'), '')
    expect(withoutDate).not.toMatch(/\d/)
  })

  it('says when an essay did not count for the day', async () => {
    proposals = [{ ...decided, decision: { ...decided.decision, counted: false, edits: {} } }]
    render(<EssayStudioParentCard token="tok" studentName="Gil" />)
    expect((await screen.findByTestId('essay-decided-entry')).textContent).toContain(en.essayStudio.approval.notCounted)
  })
})

describe('fits a narrow phone (iPhone journey, refinement pass)', () => {
  // WebKit sizes a <select> to its longest option and a grid item defaults to
  // its content's width, so the support panel once pushed an iPhone 15 page
  // sideways. jsdom lays nothing out: this pins the classes that stop it, and
  // the mobile browser journeys check the real page on WebKit.
  it('lets every select and every grid item shrink to the screen', async () => {
    render(<EssayStudioParentCard token="tok" studentName="Gil" />)
    await screen.findByTestId('essay-proposal')
    await screen.findByTestId('essay-support')
    const root = screen.getByTestId('essay-approval')
    const selects = [...root.querySelectorAll('select')]
    expect(selects.length).toBeGreaterThan(2)
    for (const s of selects) expect(s.className).toMatch(/\bmin-w-0\b.*\bmax-w-full\b|\bmax-w-full\b.*\bmin-w-0\b/)
    const grids = [...root.querySelectorAll('.grid')]
    expect(grids.length).toBeGreaterThan(1)
    for (const g of grids) for (const child of [...g.children]) expect(child.className).toMatch(/\bmin-w-0\b/)
  })

  // Shrinking was not enough: on the iPhone 15 journey a select's own option
  // text still carried 588px up through its full-width box (the journey's
  // overflow chain ended at the support panel's select). Each select clips its
  // text, and each label holding one clips what is left.
  it('clips every select and the label that holds it', async () => {
    render(<EssayStudioParentCard token="tok" studentName="Gil" />)
    await screen.findByTestId('essay-proposal')
    await screen.findByTestId('essay-support')
    const root = screen.getByTestId('essay-approval')
    for (const s of root.querySelectorAll('select')) {
      expect(s.className).toMatch(/\boverflow-hidden\b/)
      expect(s.closest('label')?.className ?? '').toMatch(/\boverflow-hidden\b/)
    }
  })
})
