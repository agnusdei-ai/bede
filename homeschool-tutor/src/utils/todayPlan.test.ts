import { describe, expect, it } from 'vitest'
import type { SessionConfig, TodayItem, TodayPlan } from '../types'
import { dayTotals, guidedDay, planFor, subjectItems, todayItems, yearForGrade } from './todayPlan'

const config: SessionConfig = {
  student_name: 'Sample Ada', grade: '4', grade_stage: '3-5',
  subjects: ['morning_time', 'mathematics', 'history', 'art_music'], session_cap_minutes: 60,
}
const plan = (date: string, items: TodayItem[]): TodayPlan => ({ date, items, child_note: '' })
const short = plan('2026-12-31', [
  { kind: 'subject', subject: 'history', focus: '', minutes: 30 },
  { kind: 'activity', id: 'walk', title: 'Sample walk', minutes: 60 },
  { kind: 'subject', subject: 'art_music', focus: '', minutes: 60 },
])

describe('planFor', () => {
  it('applies only on its own date and remembers the usual subjects', () => {
    const applied = planFor({ ...config, today: short }, '2026-12-31')
    expect(applied.subjects).toEqual(['history', 'art_music'])
    expect(applied.usual_subjects).toEqual(config.subjects)
    expect(todayItems(applied)).toEqual(short.items)
  })

  it('gives the usual plan back on another date', () => {
    const applied = planFor({ ...config, today: short }, '2026-12-31')
    const next = planFor(applied, '2027-01-01')
    expect(next.subjects).toEqual(config.subjects)
    expect(next.usual_subjects).toBeUndefined()
    expect(todayItems(next)).toBeNull()
  })

  it('returns the very same object when there is nothing to apply', () => {
    expect(planFor(config, '2026-12-31')).toBe(config)
    const stale = { ...config, today: short }
    expect(planFor(stale, '2027-01-01')).toBe(stale)
    const focused = { ...config, today: short, focused_lesson: true }
    expect(planFor(focused, '2026-12-31')).toBe(focused)
  })

  it('is idempotent', () => {
    const once = planFor({ ...config, today: short }, '2026-12-31')
    expect(planFor(once, '2026-12-31')).toEqual(once)
  })

  it('never changes the time limit, however long the plan', () => {
    const applied = planFor({ ...config, today: short }, '2026-12-31')
    expect(applied.session_cap_minutes).toBe(60)
    expect(planFor({ ...config, session_cap_minutes: undefined, today: short }, '2026-12-31').session_cap_minutes).toBeUndefined()
  })
})

describe('guided days', () => {
  const titles = { practical: 'Practical', together: 'Away' }
  it('a full day is 150 minutes of work and 170 with the two breaks', () => {
    const items = guidedDay('full', titles)
    expect(dayTotals(items)).toEqual({ minutes: 150, withBreaks: 170 })
    expect(subjectItems(items).find((i) => i.subject === 'living_books')?.minutes).toBe(30)
    expect(items.flatMap((i) => (i.kind === 'activity' ? [[i.title, i.minutes]] : [])))
      .toEqual([['Practical', 30], ['Away', 15]])
  })

  it('a shorter day keeps Art & Music', () => {
    const items = guidedDay('short', titles)
    expect(subjectItems(items).map((i) => i.subject)).toContain('art_music')
    expect(dayTotals(items).minutes).toBe(55)
  })

  it('maps grades to book-list years as the server does', () => {
    expect(['K', '1', '2', '8', '9'].map(yearForGrade)).toEqual([1, 1, 2, 8, null])
  })
})
