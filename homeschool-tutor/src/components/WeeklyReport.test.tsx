import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  fetchWeeklyReport: vi.fn(),
  fetchReportSections: vi.fn(),
  saveReportSections: vi.fn(),
  proposeReportSections: vi.fn(),
}))

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return { ...actual, ...api }
})

import '../i18n'
import ReportLayout from './ReportLayout'
import WeeklyReport from './WeeklyReport'

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset())
})
afterEach(cleanup)

describe('weekly report', () => {
  it('shows the parent\'s chosen parts in their order', async () => {
    api.fetchWeeklyReport.mockResolvedValue({
      days: 7,
      sections: ['done', 'waiting', 'held'],
      content: {
        done: [{ label: 'Adding within 20', completed: 2, unaided: 1, with_a_hint: 1, with_help: 0 }],
        waiting: { quiz_readings: 1, practice_sets: 0, essay_readings: 0 },
        held: [],
      },
    })
    render(<MemoryRouter><WeeklyReport token="t" studentName="Sample Learner One" /></MemoryRouter>)
    await screen.findByText('Adding within 20')
    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(headings).toEqual(['What got done', 'Waiting for you'])
    expect(screen.getByText('1 quiz reading to check')).toBeTruthy()
    expect(document.body.textContent).toContain('1 on their own, 1 after a nudge')
  })

  it('saves nothing until the parent presses Save', async () => {
    api.fetchReportSections.mockResolvedValue(['waiting', 'done'])
    api.proposeReportSections.mockResolvedValue(['done', 'waiting'])
    api.saveReportSections.mockImplementation(async (_t: string, s: string[]) => s)
    render(<ReportLayout token="t" sandboxPin="111222" />)
    fireEvent.click(screen.getByText('Change my weekly report'))
    await screen.findByText('Save')
    fireEvent.change(screen.getByLabelText('What to change in the weekly report'), { target: { value: 'work first' } })
    fireEvent.click(screen.getByText('Suggest'))
    await screen.findByRole('status')
    expect(api.saveReportSections).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText('Save'))
    await waitFor(() => expect(api.saveReportSections).toHaveBeenCalledWith('t', ['done', 'waiting']))
  })
})
