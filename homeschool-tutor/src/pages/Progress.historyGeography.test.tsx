/**
 * History and geography are recorded from grade 3 (owner direction
 * 2026-12-08): geography from Map Practice, always on; history from Bede's
 * lesson check-in, a judged engine on by default that can be turned off (NEW_EVIDENCE_ENGINES_ENABLED,
 * owner ruling 2026-12-10), whose row appears only while the server says
 * it is on (GET /diagnostic/evidence-areas). A K-2 child has neither row:
 * their map practice stays in the work notes.
 */
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'

const fetchSummary = vi.fn().mockResolvedValue(null)
const fetchAreas = vi.fn().mockResolvedValue({ history: false, geography: true })

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    fetchNarrationAssessments: vi.fn().mockResolvedValue([]),
    fetchLearnerProfile: vi.fn().mockResolvedValue(null),
    fetchLearnerBehaviorCheck: vi.fn().mockResolvedValue(null),
    fetchMasteryProfileSummary: (...a: unknown[]) => fetchSummary(...a),
    fetchEvidenceAreas: (...a: unknown[]) => fetchAreas(...a),
    fetchStudentUsage: vi.fn().mockResolvedValue(null),
    fetchStudentActivity: vi.fn().mockResolvedValue(null),
    fetchSubjectCoverage: vi.fn().mockResolvedValue(null),
    fetchPodActivity: vi.fn().mockResolvedValue(null),
    isFeedbackEnabled: vi.fn().mockResolvedValue(false),
  }
})

import Progress from './Progress'

const student = (name: string, grade: string, stage: string) =>
  ({ student_name: name, grade, grade_stage: stage, subjects: ['history'] }) as unknown as SessionConfig

beforeEach(() => {
  i18n.changeLanguage('en')
  fetchSummary.mockClear()
  fetchAreas.mockReset().mockResolvedValue({ history: false, geography: true })
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 404 })))
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); act(() => useSessionStore.getState().logout()) })

async function show(students: SessionConfig[]) {
  act(() => {
    useSessionStore.getState().setAuth('parent-token', 'parent')
    useSessionStore.getState().setPodStudents(students)
  })
  render(<MemoryRouter><Progress /></MemoryRouter>)
  await act(async () => { await new Promise((r) => setTimeout(r, 30)) })
}

const areasAsked = () => fetchSummary.mock.calls.map((c) => c[2])

describe('History and Geography rows', () => {
  for (const [grade, stage] of [['3', '3-5'], ['7', '6-8'], ['11', '6-8']]) {
    it(`grade ${grade}: geography, and no history once its engine is turned off`, async () => {
      await show([student('Wren', grade, stage)])
      expect(areasAsked()).toContain('geography')
      expect(areasAsked()).not.toContain('history')
      expect(screen.getByText(en.mastery.areaGeography)).toBeTruthy()
      expect(screen.queryByText(en.mastery.areaHistory)).toBeNull()
    })

    it(`grade ${grade}: both rows while history is on, its default`, async () => {
      fetchAreas.mockResolvedValue({ history: true, geography: true })
      await show([student('Wren', grade, stage)])
      expect(areasAsked()).toContain('history')
      expect(areasAsked()).toContain('geography')
      expect(screen.getByText(en.mastery.areaHistory)).toBeTruthy()
      expect(screen.getByText(en.mastery.areaGeography)).toBeTruthy()
    })
  }

  it('learning that history is on does not load the page a second time', async () => {
    // A separate evidence-areas answer once re-ran the whole load, which
    // unmounts the page body and dropped whatever the parent was doing (the
    // browser journeys' Essay Studio archive step timed out on it).
    fetchAreas.mockResolvedValue({ history: true, geography: true })
    await show([student('Wren', '7', '6-8')])
    const count = (area: string) => areasAsked().filter((a) => a === area).length
    expect(fetchAreas).toHaveBeenCalledTimes(1)
    expect(count('mathematics')).toBe(1)
    expect(count('history')).toBe(1)
    expect(count('geography')).toBe(1)
  })

  it('neither asks for nor shows them for a K-2 child, even with history on', async () => {
    fetchAreas.mockResolvedValue({ history: true, geography: true })
    await show([student('Pip', '1', 'K-2')])
    expect(areasAsked()).not.toContain('history')
    expect(areasAsked()).not.toContain('geography')
    expect(screen.queryByText(en.mastery.areaHistory)).toBeNull()
    expect(screen.queryByText(en.mastery.areaGeography)).toBeNull()
  })

  it('has the words in both languages, and says what is never recorded', () => {
    for (const locale of [en, es]) {
      expect(locale.mastery.areaHistory).toBeTruthy()
      expect(locale.mastery.areaGeography).toBeTruthy()
      for (const key of ['noHistoryMasteryData', 'historyMasteryCalibration_one', 'historyMasteryCalibration_other',
        'noGeographyMasteryData', 'geographyMasteryCalibration_one', 'geographyMasteryCalibration_other'] as const) {
        expect(locale.progress[key], key).toContain('{{name}}')
      }
    }
    expect(en.progress.noHistoryMasteryData).toMatch(/Never their opinions, which side they favour, their patriotism or their faith/)
    expect(es.progress.noHistoryMasteryData).toMatch(/Nunca sus opiniones, qué lado prefiere, su patriotismo ni su fe/)
  })
})
