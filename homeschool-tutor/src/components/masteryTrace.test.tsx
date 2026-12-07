/**
 * The grown-ups' mastery-trace views (docs/DECISIONS.md entry 56, phase 1):
 * every part says who decided it, nothing reports time, a percentage or a
 * score, the child's attempt never appears, and no child screen uses them.
 * Each guard was verified by breaking what it guards.
 */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import type { RecitationObservation, SessionTrace } from '../services/api'
import RecitationMarks from './RecitationMarks'
import SessionTraceCard from './SessionTraceCard'
import SessionSummaries from './SessionSummaries'
import RecitationObservations from './RecitationObservations'

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const OBS: RecitationObservation = {
  area: 'orators_studio', passage_id: 'scene.witches', title: 'When shall we three meet again', turn: 0,
  lines: [[{ w: 'When', s: 'said' }, { w: 'shall', s: 'said' }, { w: 'three', s: 'swapped' }, { s: 'added' }, { w: 'again', s: 'missed' }]],
  counts: { said: 2, missed: 1, swapped: 1, added: 1, total: 4 }, aid: 'hidden', lines_shown: 0, mode: 'spoken',
  checked_all: true, proposed_level: 'developing', next_step: 'try_hidden', retention: null,
}

const TRACE: SessionTrace = {
  session: 'a'.repeat(24), on: '2026-12-07',
  practice: { decided_by: 'code', skills: [{ subject_area: 'phonics', skill_id: 'cvc_blending', label: 'Blending sounds',
    first_try: 3, after_hint: 1, next_step: { kind: 'keep_practising', label: 'Blending sounds' } }] },
  lesson_checkins: { decided_by: 'bede', skills: [{ subject_area: 'mathematics', skill_id: 'oa.add_within_20',
    label: 'Add within 20', first_try: 2, after_hint: 0, next_step: { kind: 'move_on', label: 'Subtract within 20' } }] },
  recitation: { decided_by: 'educator', proposals_only: true, observations: [OBS] },
  essay: { decided_by: 'educator', drafts: ['active'], readings_awaiting_you: 1 },
}

describe('the session card', () => {
  it('labels who decided each part, as the scoring matrix does', () => {
    render(<SessionTraceCard trace={TRACE} />)
    const text = document.body.textContent ?? ''
    expect(text).toContain(en.masteryTrace.decidedCode)
    expect(text).toContain(en.masteryTrace.decidedBede)
    expect(text).toContain(en.masteryTrace.decidedYou)
    expect(text).toContain('3 right first try, 1 after a hint')
    expect(text).toContain('Next: keep practising Blending sounds')
    expect(text).toContain('Next: Subtract within 20')
    expect(text).toContain('Proposal: Developing')
    expect(text).toContain(en.masteryTrace.proposalsOnly)
  })

  it('reports no time, percentage, score or missed answer', () => {
    render(<SessionTraceCard trace={TRACE} />)
    const text = document.body.textContent ?? ''
    expect(text).not.toMatch(/%|percent|minute|second|score|wrong|incorrect|missed answer/i)
  })

  it('says plainly when nothing was checked', () => {
    render(<SessionTraceCard trace={{ ...TRACE, practice: { decided_by: 'code', skills: [] },
      lesson_checkins: { decided_by: 'bede', skills: [] },
      recitation: { decided_by: 'educator', proposals_only: true, observations: [] },
      essay: { decided_by: 'educator', drafts: [], readings_awaiting_you: 0 } }} />)
    expect(screen.getByText(en.masteryTrace.nothingChecked)).toBeTruthy()
  })
})

describe('the marks on the passage', () => {
  it('draws only the passage\'s own words, and an added word as a mark with no word', () => {
    render(<RecitationMarks lines={OBS.lines} />)
    const view = screen.getByTestId('recitation-marks')
    expect(view.querySelector('[data-mark="added"]')?.textContent).toBe(`+ ${en.masteryTrace.markAdded}`)
    expect(view.querySelector('[data-mark="swapped"]')?.textContent).toContain('three')
    expect(view.querySelector('[data-mark="missed"]')?.textContent).toContain('again')
    expect(view.querySelectorAll('[data-mark]')).toHaveLength(5)
  })
})

describe('the Progress cards', () => {
  it('render nothing while the trace is off', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => new Response(JSON.stringify(
      url.endsWith('/sessions') ? { enabled: false, sessions: [] } : { enabled: false, observations: [] }))))
    const { container } = render(<><SessionSummaries token="t" studentName="Ada" /><RecitationObservations token="t" studentName="Ada" /></>)
    await waitFor(() => expect((fetch as unknown as { mock: { calls: unknown[] } }).mock.calls.length).toBe(2))
    expect(container.textContent).toBe('')
  })

  it('show both recitation areas apart in one view', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ enabled: true, observations: [OBS] }))))
    render(<RecitationObservations token="t" studentName="Ada" />)
    await screen.findByText(en.masteryTrace.observationsTitle)
    expect(document.querySelector('[data-area="orators_studio"] [data-testid="observation"]')).toBeTruthy()
    expect(document.querySelector('[data-area="shakespeare_recitation"]')?.textContent).toContain(en.masteryTrace.noObservations)
  })
})

describe('the copy', () => {
  it('has every key in Spanish too', () => {
    const keys = (o: object, p = ''): string[] => Object.entries(o).flatMap(([k, v]) =>
      typeof v === 'object' && v ? keys(v, `${p}${k}.`) : [`${p}${k}`])
    expect(keys(es.masteryTrace).sort()).toEqual(keys(en.masteryTrace).sort())
  })
})

describe('no child screen uses the trace views', () => {
  it('only Progress and the parent\'s end-of-session summary import them', () => {
    const src = resolve(__dirname, '..')
    const files: string[] = []
    const walk = (dir: string) => readdirSync(dir).forEach((f) => {
      const p = join(dir, f)
      if (statSync(p).isDirectory()) walk(p)
      else if (/\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f)) files.push(p)
    })
    walk(src)
    const views = /from '\.\.?\/(?:components\/)?(SessionTraceCard|SessionSummaries|RecitationObservations|ObservationItem|RecitationMarks)'/
    const users = files.filter((f) => views.test(readFileSync(f, 'utf8'))).map((f) => f.slice(src.length + 1)).sort()
    expect(users).toEqual([
      'components/ObservationItem.tsx', 'components/RecitationObservations.tsx', 'components/SessionSummaries.tsx',
      'components/SessionTraceCard.tsx', 'pages/Progress.tsx', 'pages/TutorSession.tsx',
    ])
    // In TutorSession the card is only inside SessionSummaryView, which only
    // a parent's "End session" reaches.
    const session = readFileSync(join(src, 'pages/TutorSession.tsx'), 'utf8')
    expect(session.indexOf('<SessionTraceCard')).toBeGreaterThan(session.indexOf('function SessionSummaryView'))
    expect(session).toMatch(/if \(role === 'parent' && token\) \{\s*setSummaryLoading\(true\)/)
  })
})
