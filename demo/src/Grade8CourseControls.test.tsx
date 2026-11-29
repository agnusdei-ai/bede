import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import Grade8CourseControls, { type Grade8Selection } from './Grade8CourseControls'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ i18n: { language: 'en' } }) }))
afterEach(cleanup)
const lessons = [{ id: 'math', title: 'Mathematics focus', subject: 'mathematics' },
  { id: 'spanish', title: 'Spanish focus', subject: 'spanish' }]

function Harness({ load, initial = null, subjects = ['mathematics'], grade = '8' }: {
  load: (week: number, pathway: string) => Promise<{ runtime_enabled: boolean; lessons: typeof lessons }>
  initial?: Grade8Selection | null; subjects?: string[]; grade?: string
}) {
  const [value, setValue] = useState(initial)
  return <><Grade8CourseControls grade={grade} value={value} subjects={subjects} onChange={setValue} load={load} />
    <output data-testid="choice">{JSON.stringify(value)}</output></>
}
const choice = () => JSON.parse(screen.getByTestId('choice').textContent!)

describe('adult-selected Grade8 course', () => {
  it('labels Math plainly and keeps other subjects available', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, lessons })
    render(<Harness load={load} initial={{ week: 1, pathway: 'foundations' }} subjects={['mathematics', 'spanish']} />)
    await waitFor(() => expect((screen.getByLabelText('Math') as HTMLSelectElement).disabled).toBe(false))
    expect(screen.getByRole('combobox', { name: 'Math' })).toBeTruthy()
    expect(screen.queryByLabelText('Math course')).toBeNull()
    expect(screen.queryByLabelText('Mathematics pathway')).toBeNull()
    expect(screen.getByRole('group', { name: 'Spanish' })).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Specific curriculum lesson'), { target: { value: 'spanish' } })
    expect(choice()).toMatchObject({ pathway: 'foundations', lesson_id: 'spanish' })
    fireEvent.change(screen.getByLabelText('Math'), { target: { value: 'algebra' } })
    expect(choice()).toMatchObject({ pathway: 'algebra', lesson_id: null })
    await waitFor(() => expect(load).toHaveBeenCalledWith(1, 'algebra'))
    expect(screen.getByRole('group', { name: 'Spanish' })).toBeTruthy()
  })
  it('keeps other grades unchanged', () => {
    const load = vi.fn()
    render(<Harness grade="9" load={load} />)
    expect(screen.queryByRole('checkbox')).toBeNull()
    expect(load).not.toHaveBeenCalled()
  })
  it('shows nothing for an operator-disabled release when no year is chosen', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: false, lessons })
    render(<Harness load={load} />)
    await waitFor(() => expect(screen.queryByText('Loading…')).toBeNull())
    expect(screen.queryByRole('checkbox')).toBeNull()
    expect(screen.queryByText(/not active/)).toBeNull()
    expect(choice()).toBeNull()
  })
  it('keeps an already chosen year switchable off, with no status sentence', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: false, lessons })
    render(<Harness load={load} initial={{ week: 2, pathway: 'foundations' }} />)
    await waitFor(() => expect(screen.queryByText('Loading…')).toBeNull())
    expect(screen.queryByText(/not active/)).toBeNull()
    fireEvent.click(screen.getByRole('checkbox'))
    expect(choice()).toBeNull()
  })
  it('selects weeks and pathways explicitly, clearing stale lesson IDs', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, lessons })
    render(<Harness load={load} initial={{ week: 24, pathway: 'algebra', lesson_id: 'math' }} />)
    await waitFor(() => expect((screen.getByLabelText('Curriculum week') as HTMLSelectElement).disabled).toBe(false))
    expect(choice().lesson_id).toBe('math')
    fireEvent.change(screen.getByLabelText('Curriculum week'), { target: { value: '25' } })
    expect(choice()).toEqual({ week: 25, pathway: 'algebra', lesson_id: null })
    await waitFor(() => expect(load).toHaveBeenCalledWith(25, 'algebra'))
    await waitFor(() => expect((screen.getByLabelText('Math') as HTMLSelectElement).disabled).toBe(false))
    fireEvent.change(screen.getByLabelText('Math'), { target: { value: 'foundations' } })
    expect(choice().pathway).toBe('foundations')
    expect(choice().lesson_id).toBeNull()
  })
  it('preserves saved choices when metadata cannot load', async () => {
    const load = vi.fn().mockRejectedValue(new Error('offline'))
    render(<Harness load={load} initial={{ week: 36, pathway: 'algebra', lesson_id: 'math' }} />)
    await screen.findByRole('alert')
    expect(choice()).toEqual({ week: 36, pathway: 'algebra', lesson_id: 'math' })
    fireEvent.click(screen.getByRole('checkbox'))
    expect(choice()).toBeNull()
  })
  it('removes the specific lesson when its subject is removed', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, lessons })
    const initial = { week: 1, pathway: 'foundations' as const, lesson_id: 'spanish' }
    const view = render(<Harness load={load} initial={initial} subjects={['mathematics', 'spanish']} />)
    await waitFor(() => expect((screen.getByLabelText('Specific curriculum lesson') as HTMLSelectElement).disabled).toBe(false))
    view.rerender(<Harness load={load} initial={initial} subjects={['mathematics']} />)
    await waitFor(() => expect(choice().lesson_id).toBeNull())
    expect(choice().week).toBe(1)
  })
  it('names where the course comes from whenever the controls render', async () => {
    const load = vi.fn().mockResolvedValue({ runtime_enabled: true, lessons })
    render(<Harness load={load} />)
    await waitFor(() => expect((screen.getByRole('checkbox') as HTMLInputElement).disabled).toBe(false))
    expect(screen.getByTestId('course-provenance').textContent).toBe(
      'Bede’s own course, written with AI assistance and checked in independent AI review passes.')
    cleanup()
    const off = vi.fn().mockResolvedValue({ runtime_enabled: false, lessons })
    render(<Harness load={off} initial={{ week: 2, pathway: 'foundations' }} />)
    await waitFor(() => expect(screen.queryByText('Loading…')).toBeNull())
    expect(screen.getByTestId('course-provenance')).toBeTruthy()
  })
})
