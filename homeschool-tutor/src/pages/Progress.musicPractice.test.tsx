/**
 * The Music knowledge row counts Music Practice answers apart from Bede's own
 * lesson check-ins (the summary's `practice_answers`), so a family whose child
 * has only done the practice round does not read "0 so far" as nothing
 * recorded. Grades 3-12 only reach the round; the row itself is shown for
 * every grade. Both languages carry the explanation.
 */
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'

const MUSIC = {
  student_name: 'Ava', subject_area: 'music_knowledge', evidence_count: 0, calibration: true,
  practice_answers: 2, updated_at: '2026-12-11T00:00:00', gaps: [], next_steps: [],
  domains: [{
    domain: 'Tempo, dynamics and texture', average_probability: 0.62, level: 'developing',
    skills: [{ skill_id: 'music_knowledge.musical_elements', label: 'Tempo, dynamics and texture', domain: 'x', grade_band: '', probability: 0.62, level: 'developing' }],
  }],
}
const fetchSummary = vi.fn().mockImplementation(async (_t: string, _s: string, area: string) => (area === 'music_knowledge' ? MUSIC : null))

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    fetchNarrationAssessments: vi.fn().mockResolvedValue([]),
    fetchLearnerProfile: vi.fn().mockResolvedValue(null),
    fetchLearnerBehaviorCheck: vi.fn().mockResolvedValue(null),
    fetchMasteryProfileSummary: (...a: unknown[]) => fetchSummary(...(a as [string, string, string])),
    fetchStudentUsage: vi.fn().mockResolvedValue(null),
    fetchStudentActivity: vi.fn().mockResolvedValue(null),
    fetchSubjectCoverage: vi.fn().mockResolvedValue(null),
    fetchPodActivity: vi.fn().mockResolvedValue(null),
    isFeedbackEnabled: vi.fn().mockResolvedValue(false),
  }
})

import Progress from './Progress'

beforeEach(() => {
  i18n.changeLanguage('en')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 404 })))
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); act(() => useSessionStore.getState().logout()) })

async function show() {
  act(() => {
    useSessionStore.getState().setAuth('parent-token', 'parent')
    useSessionStore.getState().setPodStudents([
      { student_name: 'Ava', grade: '5', grade_stage: '3-5', subjects: ['art_music'] } as unknown as SessionConfig,
    ])
  })
  render(<MemoryRouter><Progress /></MemoryRouter>)
  await act(async () => { await new Promise((r) => setTimeout(r, 30)) })
}

describe('Progress Music knowledge row with Music Practice answers', () => {
  it('names practice answers apart from lesson check-ins', async () => {
    await show()
    expect(screen.getByText('still getting to know: 0 lesson check-ins so far, plus 2 practice answers')).toBeTruthy()
  })

  it('explains in both languages that practice answers are counted apart', () => {
    expect(en.progress.musicMasteryCalibration_other).toContain('Music Practice')
    expect(es.progress.musicMasteryCalibration_other).toContain('Práctica de Música')
    expect(en.progress.musicMasteryCalibration_one).toContain('Music Practice')
    expect(es.progress.musicMasteryCalibration_one).toContain('Práctica de Música')
  })
})
