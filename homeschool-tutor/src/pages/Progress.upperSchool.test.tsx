/**
 * Grades 9-12 are tutored. Mathematics has a 9-12 skill band (owner ruling
 * 2026-11-29), so its row is asked for and shown as for any grade. Reading,
 * Science and Nature Study are measured against their own high-school
 * domains (owner rulings 2026-11-29), so all three rows are asked for and
 * shown; the reading row carries its high-school name, since spelling is a
 * K-8 domain. Writing and the other areas are untouched.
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
// The picture-study summary is the switchable one: 'off' only when a family
// has switched the newer evidence engines off (they are on by default).
const fetchSwitchable = vi.fn().mockResolvedValue(null)

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    fetchNarrationAssessments: vi.fn().mockResolvedValue([]),
    fetchLearnerProfile: vi.fn().mockResolvedValue(null),
    fetchLearnerBehaviorCheck: vi.fn().mockResolvedValue(null),
    fetchMasteryProfileSummary: (...a: unknown[]) => fetchSummary(...a),
    fetchSwitchableMasterySummary: (...a: unknown[]) => fetchSwitchable(...a),
    fetchStudentUsage: vi.fn().mockResolvedValue(null),
    fetchStudentActivity: vi.fn().mockResolvedValue(null),
    fetchSubjectCoverage: vi.fn().mockResolvedValue(null),
    fetchPodActivity: vi.fn().mockResolvedValue(null),
    isFeedbackEnabled: vi.fn().mockResolvedValue(false),
  }
})

// Counts mounts, so a second load (which unmounts the page body while it
// reloads) shows up as a remount of a card a parent may be using.
let essayCardMounts = 0
vi.mock('../components/EssayStudioParentCard', async () => {
  const { useEffect } = await import('react')
  function CountingEssayCard() {
    useEffect(() => { essayCardMounts += 1 }, [])
    return <div data-testid="essay-parent-card" />
  }
  return { default: CountingEssayCard }
})

import Progress from './Progress'

const student = (name: string, grade: string, stage: string) =>
  ({ student_name: name, grade, grade_stage: stage, subjects: ['mathematics'] }) as unknown as SessionConfig

beforeEach(() => {
  i18n.changeLanguage('en')
  fetchSummary.mockClear()
  fetchSwitchable.mockReset()
  fetchSwitchable.mockResolvedValue(null)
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

describe('Progress for grades 9-12', () => {
  it('asks for math and reading', async () => {
    await show([student('Wren', '10', '6-8')])
    expect(screen.getByTestId('upper-school-note').textContent).toContain('Wren')
    // Changed 2026-11-29: mathematics is measured for grades 9-12 now.
    expect(areasAsked()).toContain('mathematics')
    expect(screen.getByText(en.mastery.areaMathematics)).toBeTruthy()
    // Changed again 2026-11-29: reading is measured for grades 9-12 too
    // (services/diagnostic/literacy.py's UPPER_DOMAINS), under its
    // high-school name, never "Reading & spelling".
    expect(areasAsked()).toContain('literacy')
    expect(screen.getByText(en.mastery.areaReadingUpper)).toBeTruthy()
    expect(screen.queryByText(en.mastery.areaLiteracy)).toBeNull()
    expect(areasAsked()).toContain('composition')
    // Grades 9-12 Science and Nature Study are measured against their own
    // high-school domains (services/diagnostic/science.py, nature_study.py).
    expect(areasAsked()).toContain('science')
    expect(areasAsked()).toContain('nature_study')
    expect(screen.getByText(en.mastery.areaScience)).toBeTruthy()
    expect(screen.getByText(en.mastery.areaNatureStudy)).toBeTruthy()
  })

  it('leaves out the picture study row and the Art & Music sentence when the new engines are switched off', async () => {
    fetchSwitchable.mockResolvedValue('off')
    await show([student('Wren', '10', '6-8')])
    expect(fetchSwitchable.mock.calls.map((c) => c[2])).toContain('picture_study')
    expect(screen.queryByText(en.mastery.areaPictureStudy)).toBeNull()
    expect(screen.getByTestId('upper-school-note').textContent).not.toContain(en.progress.upperSchoolNoteArtMusic)
    // Music K-8 is not behind the flag: its row stays.
    expect(areasAsked()).toContain('music_knowledge')
    expect(screen.getByText(en.mastery.areaMusic)).toBeTruthy()
  })

  // Whether picture study is switched off is learned inside the one load,
  // never in an effect of its own: an answer that changed state the load
  // depends on would reload the page and remount the Essay Studio card
  // mid-use (the #1045 failure).
  for (const answer of ['off', null] as const) {
    it(`loads once and never remounts the Essay Studio card (picture study answer ${JSON.stringify(answer)})`, async () => {
      essayCardMounts = 0
      fetchSwitchable.mockResolvedValue(answer)
      await show([student('Wren', '10', '6-8')])
      expect(screen.getByTestId('essay-parent-card')).toBeTruthy()
      const mountsAfterLoad = essayCardMounts
      await act(async () => { await new Promise((r) => setTimeout(r, 80)) })
      // One load: every area asked for once, the switchable one included.
      expect(fetchSwitchable).toHaveBeenCalledTimes(1)
      expect(areasAsked().filter((a) => a === 'music_knowledge')).toHaveLength(1)
      // And nothing after it remounts the card a parent is using.
      expect(essayCardMounts).toBe(mountsAfterLoad)
    })
  }

  it('shows the picture study row and the Art & Music sentence by default', async () => {
    await show([student('Wren', '10', '6-8')])
    expect(screen.getByText(en.mastery.areaPictureStudy)).toBeTruthy()
    expect(screen.getByTestId('upper-school-note').textContent).toContain(en.progress.upperSchoolNoteArtMusic)
  })

  it('shows the picture study row for a K-8 learner by default, never the 9-12 sentence', async () => {
    await show([student('Cal', '4', '3-5')])
    expect(screen.getByText(en.mastery.areaPictureStudy)).toBeTruthy()
    expect(screen.queryByTestId('upper-school-note')).toBeNull()
  })

  it('has the picture study wording in both languages, and it never measures liking or drawing', () => {
    expect(en.mastery.areaPictureStudy).toBe('Picture study')
    expect(es.mastery.areaPictureStudy).toBe('Estudio de obras de arte')
    for (const text of [en.progress.noPictureStudyMasteryData, es.progress.noPictureStudyMasteryData,
      en.progress.pictureStudyMasteryCalibration_one, en.progress.pictureStudyMasteryCalibration_other,
      es.progress.pictureStudyMasteryCalibration_one, es.progress.pictureStudyMasteryCalibration_other]) {
      expect(text).toContain('{{name}}')
    }
    expect(en.progress.noPictureStudyMasteryData).toMatch(/Never whether they liked it or how well they draw/)
    expect(es.progress.noPictureStudyMasteryData).toMatch(/Nunca si le gustó ni qué tan bien dibuja/)
    expect(en.progress.upperSchoolNoteArtMusic).toMatch(/fine arts course/)
    expect(es.progress.upperSchoolNoteArtMusic).toMatch(/bellas artes/)
  })

  for (const grade of ['9', '11', '12']) {
    it(`shows the reading, Science and Nature Study rows for grade ${grade}`, async () => {
      await show([student('Wren', grade, '6-8')])
      expect(areasAsked()).toContain('literacy')
      expect(screen.getByText(en.mastery.areaReadingUpper)).toBeTruthy()
      expect(areasAsked()).toContain('science')
      expect(areasAsked()).toContain('nature_study')
      expect(screen.getByText(en.mastery.areaScience)).toBeTruthy()
      expect(screen.getByText(en.mastery.areaNatureStudy)).toBeTruthy()
    })
  }

  it('says nothing of the kind for a grade 8 learner, who is still asked for both', async () => {
    await show([student('Cal', '8', '6-8')])
    expect(screen.queryByTestId('upper-school-note')).toBeNull()
    expect(areasAsked()).toContain('mathematics')
    expect(areasAsked()).toContain('literacy')
    // Grades 3-8 keep the reading-and-spelling row and its name.
    expect(screen.getByText(en.mastery.areaLiteracy)).toBeTruthy()
    expect(screen.queryByText(en.mastery.areaReadingUpper)).toBeNull()
  })

  it('has the high-school reading row wording in both languages', () => {
    expect(en.mastery.areaReadingUpper).toBe('Reading')
    expect(es.mastery.areaReadingUpper).toBe('Lectura')
    for (const text of [en.progress.noUpperReadingMasteryData, en.progress.upperReadingMasteryCalibration,
      es.progress.noUpperReadingMasteryData, es.progress.upperReadingMasteryCalibration]) {
      expect(text).toContain('{{name}}')
      // Spelling is a K-8 domain; the high-school row never names it.
      expect(text).not.toMatch(/spelling|ortograf/i)
    }
  })

  it('has the note in both languages', () => {
    expect(en.progress.upperSchoolNote).toMatch(/grades 9–12/)
    expect(es.progress.upperSchoolNote).toMatch(/grados 9–12/)
    // The note no longer says math is a K-8 instrument.
    expect(en.progress.upperSchoolNote).not.toMatch(/math skill map and the reading engine/)
    expect(en.progress.upperSchoolNote).toMatch(/high-school skill map/)
    expect(es.progress.upperSchoolNote).toMatch(/preparatoria/)
    // It names what Science and Nature Study record for these grades.
    expect(en.progress.upperSchoolNote).toMatch(/Science against the year's course/)
    expect(en.progress.upperSchoolNote).toMatch(/Nature Study against the field work/)
    expect(es.progress.upperSchoolNote).toMatch(/las ciencias con el curso del año/)
    expect(es.progress.upperSchoolNote).toMatch(/estudio de la naturaleza/)
    // It names what reading records for these grades.
    expect(en.progress.upperSchoolNote).toMatch(/reading against the year's literature, composition and logic courses/)
    expect(es.progress.upperSchoolNote).toMatch(/la lectura con los cursos de literatura, redacción y lógica del año/)
    // Owner direction 2026-11-29: the note says what is recorded, never what
    // is missing.
    for (const note of [en.progress.upperSchoolNote, es.progress.upperSchoolNote]) {
      expect(note).not.toMatch(/K–8|K-8|reading engine|motor de lectura|not shown|no se muestra/)
    }
  })
})
