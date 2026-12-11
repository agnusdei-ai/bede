/**
 * The three Grade 8 course subjects (Spanish, Computing & Research, Movement
 * & Health Literacy) record evidence for grade 8 only (the backend's
 * services/diagnostic/course_engine.py), so their rows are asked for and
 * shown for a grade 8 learner and for no one else. Health knowledge is what
 * the learner can explain, never anything about their own body (owner
 * ruling 2026-12-08), and the row's wording says so in both languages.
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

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    fetchNarrationAssessments: vi.fn().mockResolvedValue([]),
    fetchLearnerProfile: vi.fn().mockResolvedValue(null),
    fetchLearnerBehaviorCheck: vi.fn().mockResolvedValue(null),
    fetchMasteryProfileSummary: (...a: unknown[]) => fetchSummary(...a),
    fetchStudentUsage: vi.fn().mockResolvedValue(null),
    fetchStudentActivity: vi.fn().mockResolvedValue(null),
    fetchSubjectCoverage: vi.fn().mockResolvedValue(null),
    fetchPodActivity: vi.fn().mockResolvedValue(null),
    isFeedbackEnabled: vi.fn().mockResolvedValue(false),
  }
})

import Progress from './Progress'

const student = (name: string, grade: string, stage: string) =>
  ({ student_name: name, grade, grade_stage: stage, subjects: ['mathematics'] }) as unknown as SessionConfig

const COURSE_AREAS = ['spanish_course', 'computing', 'health_literacy']
const COURSE_LABELS = [en.mastery.areaSpanishCourse, en.mastery.areaComputing, en.mastery.areaHealthLiteracy]

beforeEach(() => {
  i18n.changeLanguage('en')
  fetchSummary.mockClear()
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

describe('Progress for the Grade 8 course subjects', () => {
  it('asks for all three for a grade 8 learner and shows a row only where a summary came back', async () => {
    // No evidence yet, or the engines turned off (NEW_EVIDENCE_ENGINES_ENABLED): the server
    // serves no summary, and Progress shows no row rather than an empty one.
    await show([student('Cal', '8', '6-8')])
    for (const area of COURSE_AREAS) expect(areasAsked()).toContain(area)
    for (const label of COURSE_LABELS) expect(screen.queryByText(label)).toBeNull()
  })

  it('shows the rows once the server serves their summaries', async () => {
    fetchSummary.mockImplementation((_t: unknown, _s: unknown, area: string) =>
      Promise.resolve(COURSE_AREAS.includes(area)
        ? { student_name: 'Cal', subject_area: area, evidence_count: 1, calibration: true,
            domains: [], gaps: [], next_steps: [], updated_at: '2026-12-08T00:00:00' }
        : null))
    try {
      await show([student('Cal', '8', '6-8')])
      for (const label of COURSE_LABELS) expect(screen.getByText(label)).toBeTruthy()
      // The health row's label is "Health knowledge", never "health" or "fitness".
      expect(en.mastery.areaHealthLiteracy).toBe('Health knowledge')
    } finally {
      fetchSummary.mockReset()
      fetchSummary.mockResolvedValue(null)
    }
  })

  // #1045's lesson: a gate decided by a second, later fetch flipped state
  // after the first load, sat in the load effect's dependencies, and
  // reloaded the page mid-use. These rows are decided from the saved grade
  // and fetched inside the one load, so the page loads exactly once,
  // whether or not the summaries come back.
  for (const served of [false, true]) {
    it(`loads the page exactly once (summaries ${served ? 'served' : 'absent'})`, async () => {
      fetchSummary.mockImplementation((_t: unknown, _s: unknown, area: string) =>
        Promise.resolve(served && COURSE_AREAS.includes(area)
          ? { student_name: 'Cal', subject_area: area, evidence_count: 1, calibration: true,
              domains: [], gaps: [], next_steps: [], updated_at: '2026-12-08T00:00:00' }
          : null))
      try {
        await show([student('Cal', '8', '6-8')])
        await act(async () => { await new Promise((r) => setTimeout(r, 120)) })
        const counts = new Map<string, number>()
        for (const area of areasAsked()) counts.set(area, (counts.get(area) ?? 0) + 1)
        for (const area of ['mathematics', ...COURSE_AREAS]) expect(counts.get(area)).toBe(1)
      } finally {
        fetchSummary.mockReset()
        fetchSummary.mockResolvedValue(null)
      }
    })
  }

  for (const grade of ['7', '9', '4']) {
    it(`neither asks for nor shows them for grade ${grade}`, async () => {
      await show([student('Ada', grade, grade === '4' ? '3-5' : '6-8')])
      for (const area of COURSE_AREAS) expect(areasAsked()).not.toContain(area)
      for (const label of COURSE_LABELS) expect(screen.queryByText(label)).toBeNull()
    })
  }

  it('has the rows in both languages, and the health row never measures the body', () => {
    for (const key of ['areaSpanishCourse', 'areaComputing', 'areaHealthLiteracy'] as const) {
      expect(en.mastery[key]).toBeTruthy()
      expect(es.mastery[key]).toBeTruthy()
    }
    for (const locale of [en, es]) {
      for (const key of ['noSpanishCourseMasteryData', 'spanishCourseMasteryCalibration_other',
        'noComputingMasteryData', 'computingMasteryCalibration_other',
        'noHealthLiteracyMasteryData', 'healthLiteracyMasteryCalibration_other'] as const) {
        expect(locale.progress[key]).toContain('{{name}}')
      }
    }
    expect(en.progress.noHealthLiteracyMasteryData).toMatch(/Never anything about your child's own body, fitness, eating or exercise/)
    expect(es.progress.noHealthLiteracyMasteryData).toMatch(/Nunca nada sobre el propio cuerpo/)
  })
})
