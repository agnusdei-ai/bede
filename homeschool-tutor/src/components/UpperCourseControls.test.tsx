import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import UpperCourseControls, { type UpperSelection } from './UpperCourseControls'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { validUpperLesson } from './UpperLessonPreview'

const grade9Parts = import.meta.glob('../../../homeschool-api/data/curriculum/upper-student/g9-*.json', { eager: true, import: 'default' })

// Read at run time, never imported: the UI image builds from homeschool-tutor/
// alone and type-checks src/, where an import of a file outside that folder
// fails `npm run build` (full-stack-boot, from #1000 until this fix).
type Grade9Row = { id: string; title: string; entry_evidence: string; safety: { stop_escalation: string } }
const grade9Science = JSON.parse(readFileSync(resolve(import.meta.dirname,
  '../../../homeschool-api/data/curriculum/upper-student/g9-science.json'), 'utf8')) as Grade9Row[]

vi.mock('react-i18next', () => ({ useTranslation: () => ({ i18n: { language: 'en' } }) }))
afterEach(() => { cleanup(); vi.restoreAllMocks() })
const lessons = [{ id: 'g10-year-mathematics-w01', title: 'Week 1: Proof', subject: 'mathematics' },
  { id: 'g10-year-spanish-w01', title: 'Week 1: Saludos', subject: 'spanish' }]

function Harness({ load, initial = null, subjects = ['mathematics'], grade = '10' }: {
  load: (grade: string, week: number) => Promise<{ runtime_enabled: boolean; lessons: typeof lessons }>
  initial?: UpperSelection | null; subjects?: string[]; grade?: string
}) {
  const [value, setValue] = useState(initial)
  return <><UpperCourseControls grade={grade} value={value} subjects={subjects} onChange={setValue} load={load} />
    <output data-testid="choice">{JSON.stringify(value)}</output></>
}
const choice = () => JSON.parse(screen.getByTestId('choice').textContent!)

const readable = {
  ...lessons[0], objectives: ['Justify each transformation.'], entry_evidence: 'Explain an equivalent expression.',
  steps: [
    { mode: 'explicit_teaching', instruction: 'Compare both sides before making a change.', minutes: 15 },
    { mode: 'worked_example', instruction: 'PRIVATE ADULT MODEL', minutes: 10 },
  ],
  assessments: [{ kind: 'independent', prompt: 'Explain why your transformation preserves equality.', key_rubric: 'PRIVATE KEY' }],
  safety: { hazards: ['Use only the paper activity.'], supervision: 'Adult checks materials.',
    stop_escalation: 'Stop when the instructions are unclear.', safer_alternative: 'Discuss the supplied diagram.' },
  access: { construct: 'Reasoning', supports: ['Large print'], alternative_response: 'Verbatim scribe' },
  sources: [{ title: 'Bede original guide', edition: '2026', locator: 'Week 1', url: 'bede-original://lesson',
    attribution: 'Copyright Agnus Dei.', notices: ['All rights reserved.'] }],
}

describe('student lesson previews', () => {
  it('accepts every installed Grade 9 public lesson without exposing private fields', () => {
    const rows = Object.values(grade9Parts).flatMap(value => value as unknown[])
    expect(rows).toHaveLength(432)
    rows.forEach(row => expect(validUpperLesson(row)).toBe(true))
  })
  it.each([1, 19, 22, 36])('renders the installed Grade 9 science lesson for week %s', async week => {
    const row = grade9Science[week - 1]
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, grade: '9', week, lessons: [row] })
    render(<Harness grade="9" subjects={['science']} load={load} initial={{ week, lesson_id: row.id }} />)
    await screen.findByText(`Preview the lesson: ${row.title}`)
    expect(screen.getByText(row.entry_evidence)).toBeTruthy()
    expect(screen.getByText(row.safety.stop_escalation)).toBeTruthy()
  })
  it('renders actual instruction, objectives and checks but never adult fields', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, grade: '10', week: 1, lessons: [readable] })
    render(<Harness load={load} initial={{ week: 1 }} />)
    await screen.findByText('Preview the lesson: Week 1: Proof')
    expect(screen.getByText(readable.objectives[0])).toBeTruthy()
    expect(screen.getByText(readable.steps[0].instruction)).toBeTruthy()
    expect(screen.getByText(readable.assessments[0].prompt)).toBeTruthy()
    expect(screen.getByText(readable.safety.stop_escalation)).toBeTruthy()
    expect(screen.getByText(readable.access.alternative_response)).toBeTruthy()
    expect(screen.queryByText(/PRIVATE/)).toBeNull()
  })
  it('preserves an unavailable saved lesson and asks for an explicit replacement', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, lessons: [readable] })
    render(<Harness load={load} initial={{ week: 1, lesson_id: 'old-lesson' }} />)
    await screen.findByRole('alert')
    expect(choice().lesson_id).toBe('old-lesson')
    expect(screen.queryByText(/Preview the lesson:/)).toBeNull()
  })
  it('rejects wrong-grade data without modifying the saved selection', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, grade: '12', week: 1, lessons: [readable] })
    render(<Harness load={load} initial={{ week: 1 }} />)
    expect((await screen.findByRole('alert')).textContent).toContain('Could not load')
    expect(choice()).toEqual({ week: 1 })
    expect(screen.queryByText(/Preview the lesson:/)).toBeNull()
  })
  it('rejects malformed lesson content instead of crashing the preview', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, lessons: [{ ...readable, steps: [{}] }] })
    render(<Harness load={load} initial={{ week: 1 }} />)
    await screen.findByRole('alert')
    expect(screen.queryByText(/Preview the lesson:/)).toBeNull()
  })
  it('removes the old preview immediately when the requested week changes', async () => {
    const load = vi.fn().mockResolvedValueOnce({ runtime_enabled: true, lessons: [readable] })
      .mockImplementationOnce(() => new Promise(() => {}))
    render(<Harness load={load} initial={{ week: 1 }} />)
    await screen.findByText(/Preview the lesson:/)
    fireEvent.change(screen.getByLabelText('Curriculum week'), { target: { value: '19' } })
    expect(screen.queryByText(/Preview the lesson:/)).toBeNull()
    expect(choice().week).toBe(19)
  })
  it('prints only the public lesson including safety, access and attribution', async () => {
    const document = window.document.implementation.createHTMLDocument()
    const print = vi.fn()
    const popup = { document, print, focus: vi.fn(), close: vi.fn(), opener: {} }
    vi.spyOn(window, 'open').mockReturnValue(popup as unknown as Window)
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, lessons: [readable] })
    render(<Harness load={load} initial={{ week: 1 }} />)
    await screen.findByText(/Preview the lesson:/)
    fireEvent.click(screen.getByText('Print lesson'))
    expect(print).toHaveBeenCalledOnce()
    expect(popup.opener).toBeNull()
    expect(document.body.textContent).toContain(readable.safety.stop_escalation)
    expect(document.body.textContent).toContain('Copyright Agnus Dei.')
    expect(document.body.textContent).not.toContain('PRIVATE')
    expect(document.body.querySelector('output')).toBeNull()
  })
  it('preserves the selected lesson when printing is blocked', async () => {
    vi.spyOn(window, 'open').mockReturnValue(null)
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, lessons: [readable] })
    render(<Harness load={load} initial={{ week: 1, lesson_id: readable.id }} />)
    await screen.findByText(/Preview the lesson:/)
    fireEvent.click(screen.getByText('Print lesson'))
    expect((await screen.findByRole('alert')).textContent).toContain('Could not open printing')
    expect(choice().lesson_id).toBe(readable.id)
  })
  it('distinguishes tutoring availability from the original full-programme scope', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, lessons: [readable],
      programme_scope: { full_programme_ready: false, target_weekly_minutes: 1950 } })
    render(<Harness load={load} initial={{ week: 1 }} />)
    await screen.findByText(/32.5-hour weekly program is not yet complete/)
  })
})

describe('adult-selected Grades 9-12 year', () => {
  it('loads the selected grade and week and labels Math plainly', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, lessons })
    render(<Harness load={load} />)
    await waitFor(() => expect((screen.getByRole('checkbox') as HTMLInputElement).disabled).toBe(false))
    expect(load).toHaveBeenCalledWith('10', 1)
    fireEvent.click(screen.getByRole('checkbox'))
    expect(choice()).toMatchObject({ release_id: 'bede-upper-2026-reviewed', week: 1, lesson_id: null })
    expect(screen.getByRole('group', { name: 'Math' })).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Specific curriculum lesson'), { target: { value: 'g10-year-mathematics-w01' } })
    expect(choice()).toMatchObject({ lesson_id: 'g10-year-mathematics-w01' })
    fireEvent.change(screen.getByLabelText('Curriculum week'), { target: { value: '36' } })
    expect(choice()).toMatchObject({ week: 36, lesson_id: null })
    await waitFor(() => expect(load).toHaveBeenCalledWith('10', 36))
    expect(screen.queryByText(/not human acceptance|separate AI passes/)).toBeNull()
  })
  it('does not appear for other grades', () => {
    const load = vi.fn()
    render(<Harness grade="8" load={load} />)
    expect(screen.queryByRole('checkbox')).toBeNull()
    expect(load).not.toHaveBeenCalled()
  })
  it('shows nothing when the operator disabled the release and no year is chosen', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: false, lessons })
    render(<Harness load={load} />)
    await waitFor(() => expect(screen.queryByText('Loading…')).toBeNull())
    expect(screen.queryByRole('checkbox')).toBeNull()
    expect(screen.queryByText(/not active/)).toBeNull()
    expect(choice()).toBeNull()
  })
  it('keeps an already chosen year switchable off, with no status sentence', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: false, lessons })
    render(<Harness load={load} initial={{ week: 3, lesson_id: null }} />)
    await waitFor(() => expect(screen.queryByText('Loading…')).toBeNull())
    expect(screen.queryByText(/not active/)).toBeNull()
    fireEvent.click(screen.getByRole('checkbox'))
    expect(choice()).toBeNull()
  })
  it('names where the course comes from whenever the controls render', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, lessons })
    render(<Harness load={load} />)
    await waitFor(() => expect((screen.getByRole('checkbox') as HTMLInputElement).disabled).toBe(false))
    expect(screen.getByTestId('course-provenance').textContent).toBe(
      'Bede’s own course, written with AI assistance and checked in independent AI review passes.')
    cleanup()
    const off = vi.fn().mockResolvedValue({ runtime_enabled: false, lessons })
    render(<Harness load={off} initial={{ week: 3, lesson_id: null }} />)
    await waitFor(() => expect(screen.queryByText('Loading…')).toBeNull())
    expect(screen.getByTestId('course-provenance')).toBeTruthy()
  })
})
