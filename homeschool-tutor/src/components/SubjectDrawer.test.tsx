import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import type { SessionConfig, Subject } from '../types'
import SubjectDrawer from './SubjectDrawer'

const subjects: Subject[] = ['morning_time', 'mathematics', 'history']
const onNext = vi.fn()

function show(currentSubject: Subject, completed: Subject[]) {
  render(<SubjectDrawer open subjects={subjects} currentSubject={currentSubject} completed={completed}
    config={{} as SessionConfig} onNext={onNext} onClose={() => {}} />)
}

afterEach(cleanup)

it('offers the next subject on the last one while an earlier one is still open', () => {
  show('history', ['morning_time'])
  fireEvent.click(screen.getByText('Next Subject'))
  expect(onNext).toHaveBeenCalled()
})

it('does not offer one when only the last subject is left', () => {
  show('history', ['morning_time', 'mathematics'])
  expect(screen.queryByText('Next Subject')).toBeNull()
})

it('says the day is finished when every subject is done', () => {
  show('history', subjects)
  expect(screen.queryByText('Next Subject')).toBeNull()
  expect(screen.getByText('All subjects complete for today')).toBeTruthy()
})

const today = {
  date: '2026-12-31',
  child_note: 'Sample note: start with your copywork.',
  items: [
    { kind: 'subject' as const, subject: 'history' as const, focus: 'Sample focus: page 4', minutes: 25 },
    { kind: 'activity' as const, id: 'walk1', title: 'Sample nature walk', minutes: 15 },
    { kind: 'subject' as const, subject: 'mathematics' as const, focus: '', minutes: 10 },
  ],
}
const planned = {
  student_name: 'Sample Ada', today, subjects: ['history', 'mathematics'],
  usual_subjects: ['morning_time', 'mathematics', 'history'],
  lesson_focus: 'PRIVATE-FOCUS', learning_support: ['PRIVATE-SUPPORT'],
  lesson_resume: [{ subject: 'history', stopped_at: 'PRIVATE-RESUME' }],
} as unknown as SessionConfig

function showPlan(currentSubject: Subject = 'history', completed: Subject[] = [], config = planned) {
  return render(<SubjectDrawer open subjects={config.subjects} currentSubject={currentSubject} completed={completed}
    config={config} onNext={onNext} onClose={() => {}} />)
}

it("shows today's list in order with the note, and no private note", () => {
  localStorage.clear()
  const { container } = showPlan()
  const text = container.textContent!
  const at = (s: string) => text.indexOf(s)
  expect(at('Sample note')).toBeGreaterThan(-1)
  expect(at('Sample note')).toBeLessThan(at('History & Geography'))
  expect(at('History & Geography')).toBeLessThan(at('Sample nature walk'))
  expect(at('Sample nature walk')).toBeLessThan(at('Mathematics'))
  expect(text).toContain('Sample focus: page 4')
  expect(text).toContain('25m')
  expect(container.innerHTML).not.toContain('PRIVATE-')
})

it('keeps a tick on this device for that date only, and sends nothing', () => {
  localStorage.clear()
  const fetchSpy = vi.spyOn(globalThis, 'fetch')
  const box = () => screen.getByRole('checkbox', { name: 'Mark "Sample nature walk" as done' }) as HTMLInputElement
  showPlan()
  fireEvent.click(box())
  expect(box().checked).toBe(true)
  cleanup()
  showPlan()
  expect(box().checked).toBe(true)
  const stored = localStorage.getItem('bede-today-ticks')!
  expect(stored).not.toContain('Sample')
  cleanup()
  showPlan('history', [], { ...planned, today: { ...today, date: '2027-01-01' } })
  expect(box().checked).toBe(false)
  expect(fetchSpy).not.toHaveBeenCalled()
  fetchSpy.mockRestore()
})

it('lets the child finish on the last subject with an activity unticked', () => {
  localStorage.clear()
  showPlan('mathematics', ['history'])
  fireEvent.click(screen.getByText("I'm finished"))
  expect(onNext).toHaveBeenCalled()
})

it('still shows the current subject when a newer plan dropped it', () => {
  showPlan('morning_time')
  expect(screen.getByText('Morning Time')).toBeTruthy()
})

it('is in Spanish for a Spanish lesson', async () => {
  await i18n.changeLanguage('es')
  showPlan('mathematics', ['history'])
  for (const text of ['Plan de hoy', 'Una nota para ti', 'Fuera de la pantalla', 'Ya terminé']) {
    expect(screen.getByText(text)).toBeTruthy()
  }
  await i18n.changeLanguage('en')
})
