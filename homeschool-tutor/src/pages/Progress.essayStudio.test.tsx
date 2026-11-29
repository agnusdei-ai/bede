/**
 * Progress carries the Essay Studio card for every grade Essay Studio
 * serves. It once checked grades 6-12 only, so the parent of a grade 3-5
 * writer had nowhere to approve Bede's readings (found by the browser
 * journeys, refinement pass).
 */
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    fetchNarrationAssessments: vi.fn().mockResolvedValue([]),
    fetchLearnerProfile: vi.fn().mockResolvedValue(null),
    fetchLearnerBehaviorCheck: vi.fn().mockResolvedValue(null),
    fetchMasteryProfileSummary: vi.fn().mockResolvedValue(null),
    fetchStudentUsage: vi.fn().mockResolvedValue(null),
    fetchStudentActivity: vi.fn().mockResolvedValue(null),
    fetchSubjectCoverage: vi.fn().mockResolvedValue(null),
    fetchPodActivity: vi.fn().mockResolvedValue(null),
    isFeedbackEnabled: vi.fn().mockResolvedValue(false),
  }
})
vi.mock('../components/EssayStudioParentCard', () => ({
  default: ({ studentName }: { studentName: string }) => <div data-testid="essay-parent-card">{studentName}</div>,
}))

import Progress from './Progress'

const student = (grade: string, stage: string) =>
  ({ student_name: 'Gil', grade, grade_stage: stage, subjects: ['language_arts'] }) as unknown as SessionConfig

beforeEach(() => {
  i18n.changeLanguage('en')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 404 })))
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); act(() => useSessionStore.getState().logout()) })

async function show(s: SessionConfig) {
  act(() => {
    useSessionStore.getState().setAuth('parent-token', 'parent')
    useSessionStore.getState().setPodStudents([s])
  })
  render(<MemoryRouter><Progress /></MemoryRouter>)
  await act(async () => { await new Promise((r) => setTimeout(r, 30)) })
}

describe('Progress and Essay Studio', () => {
  it.each([['3', '3-5'], ['4', '3-5'], ['5', '3-5'], ['6', '6-8'], ['7', '6-8'], ['12', '6-8']])(
    'shows the Essay Studio card for grade %s', async (grade, stage) => {
      await show(student(grade, stage))
      expect(screen.getByTestId('essay-parent-card').textContent).toBe('Gil')
    })

  it.each([['K', 'K-2'], ['2', 'K-2']])('shows no Essay Studio card for grade %s', async (grade, stage) => {
    await show(student(grade, stage))
    expect(screen.queryByTestId('essay-parent-card')).toBeNull()
  })
})
