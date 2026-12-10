/**
 * Latin and Greek rows (services/diagnostic/classical_languages.py): shown,
 * and asked for, only for a student whose saved plan has the subject, at
 * every grade, in both locales.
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

describe('Latin and Greek rows', () => {
  it.each(['K', '5', '10'])('grade %s: a student taking both gets both rows', async (grade) => {
    const s = { ...student('Ada', grade, grade === '10' ? '6-8' : grade === '5' ? '3-5' : 'K-2'), subjects: ['latin', 'greek'] } as unknown as SessionConfig
    await show([s])
    expect(areasAsked()).toContain('latin')
    expect(areasAsked()).toContain('greek')
    expect(screen.getByText(en.mastery.areaLatin)).toBeTruthy()
    expect(screen.getByText(en.mastery.areaGreek)).toBeTruthy()
  })

  it('a student taking neither gets neither row', async () => {
    await show([student('Ben', '5', '3-5')])
    expect(screen.queryByText(en.mastery.areaLatin)).toBeNull()
    expect(screen.queryByText(en.mastery.areaGreek)).toBeNull()
  })

  // The rows are gated on the plan when RENDERING, never in the load's
  // dependencies: a dependency that changes after the first load reloads the
  // whole page and remounts what a parent is in the middle of using (#1045's
  // Browser journeys). So the page loads once, and adding Latin to the plan
  // while Progress is open shows the row without a second load.
  it('loads once, and a plan change shows the row without reloading', async () => {
    await show([student('Cy', '5', '3-5')])
    const loads = () => areasAsked().filter((a) => a === 'mathematics').length
    expect(loads()).toBe(1)
    expect(areasAsked()).toContain('latin')
    await act(async () => {
      useSessionStore.getState().setPodStudents([{ ...student('Cy', '5', '3-5'), subjects: ['mathematics', 'latin'] } as unknown as SessionConfig])
      await new Promise((r) => setTimeout(r, 30))
    })
    expect(loads()).toBe(1)
    expect(screen.getByText(en.mastery.areaLatin)).toBeTruthy()
  })

  it('every row string exists in both locales', () => {
    for (const loc of [en, es] as const) {
      expect(loc.mastery.areaLatin && loc.mastery.areaGreek).toBeTruthy()
      for (const k of ['noLatinMasteryData', 'latinMasteryCalibration_one', 'latinMasteryCalibration_other',
        'noGreekMasteryData', 'greekMasteryCalibration_one', 'greekMasteryCalibration_other'] as const) {
        expect((loc.progress as Record<string, string>)[k]).toBeTruthy()
      }
      expect(Object.keys(loc.classicalPractice.prompt)).toEqual(Object.keys(en.classicalPractice.prompt))
      expect(Object.keys(loc.classicalPractice.watch)).toEqual(Object.keys(en.classicalPractice.watch))
    }
  })
})
