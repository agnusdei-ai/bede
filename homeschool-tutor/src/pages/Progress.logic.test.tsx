/**
 * The Logic row on Progress: grades 3-12 only, because Logic is never offered
 * for K-2 and the backend (services/diagnostic/logic.py) records nothing for
 * K-2. A K-2 child's page neither asks for the area nor shows a row that
 * could never have data. Both languages name the row.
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
  ({ student_name: name, grade, grade_stage: stage, subjects: ['logic'] }) as unknown as SessionConfig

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

describe('Progress Logic row', () => {
  it.each([['4', '3-5'], ['7', '6-8'], ['11', '6-8']])('asks for and shows logic at grade %s', async (grade, stage) => {
    await show([student('Ava', grade, stage)])
    expect(areasAsked()).toContain('logic')
    expect(screen.getByText(en.mastery.areaLogic)).toBeTruthy()
  })

  it('never asks for or shows logic for a K-2 child', async () => {
    await show([student('Kit', '1', 'K-2')])
    expect(areasAsked()).not.toContain('logic')
    expect(screen.queryByText(en.mastery.areaLogic)).toBeNull()
  })

  it('names the row in both languages', () => {
    expect(en.mastery.areaLogic).toBe('Logic')
    expect(es.mastery.areaLogic).toBe('Lógica')
  })
})
