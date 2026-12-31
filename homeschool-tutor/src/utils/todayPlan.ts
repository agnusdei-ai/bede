/**
 * Today's plan (a parent's dated list for one child): the pure rules the
 * tablet applies, plus the two small calls that read the saved plan.
 *
 * A plan applies only when its date is this session's local date, so the
 * usual plan comes back the next day by itself. It reorders or swaps the
 * day's subjects and never touches the parent's time limit.
 */
import { fetchStudentConfig } from '../services/api'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig, Subject, TodayItem, TodayPlan } from '../types'

export const TODAY_MAX_ITEMS = 16
export const TODAY_TITLE_MAX = 120
export const TODAY_FOCUS_MAX = 300
export const TODAY_NOTE_MAX = 500
export const TODAY_MIN_MINUTES = 5
export const TODAY_MAX_MINUTES = 60
export const TODAY_ACTIVITY_MINUTES = 15
/** Subjects and activities together; breaks are extra (models/schemas.py). */
export const TODAY_MAX_TOTAL_MINUTES = 150
export const TODAY_FETCH_TIMEOUT_MS = 4000

export type SubjectItem = Extract<TodayItem, { kind: 'subject' }>

export const subjectItems = (items: readonly TodayItem[]): SubjectItem[] =>
  items.filter((i): i is SubjectItem => i.kind === 'subject' && !!i.subject)

/** The config this device should run on `localDate`. The same object when
 *  there is nothing to apply; idempotent. */
export function planFor(config: SessionConfig, localDate: string): SessionConfig {
  const usual = config.usual_subjects ?? config.subjects
  const today = config.today
  const subjects = !config.focused_lesson && today && today.date === localDate
    ? subjectItems(today.items).map((i) => i.subject)
    : []
  if (subjects.length === 0) {
    if (!config.usual_subjects) return config
    const { usual_subjects: _applied, ...rest } = config
    return { ...rest, subjects: usual }
  }
  return { ...config, subjects, usual_subjects: usual }
}

/** Today's items, only while the plan is applied. */
export function todayItems(config: SessionConfig | null | undefined): TodayItem[] | null {
  return config?.usual_subjects && config.today ? config.today.items : null
}

export function newActivityId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(6))
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

const subjectItem = (subject: Subject, minutes: number): TodayItem =>
  ({ kind: 'subject', subject, focus: '', minutes })

export function guidedDay(
  kind: 'full' | 'short',
  titles: { practical: string; together: string },
): TodayItem[] {
  if (kind === 'short') {
    return [subjectItem('morning_time', 20), subjectItem('mathematics', 20), subjectItem('art_music', 15)]
  }
  const activity = (title: string, minutes: number): TodayItem =>
    ({ kind: 'activity', id: newActivityId(), title, minutes })
  return [
    subjectItem('morning_time', 20),
    subjectItem('mathematics', 20),
    subjectItem('language_arts', 20),
    subjectItem('living_books', 30),
    subjectItem('art_music', 15),
    activity(titles.practical, 30),
    activity(titles.together, 15),
  ]
}

/** Minutes of work, and with the required ten-minute break after each hour. */
export function dayTotals(items: readonly TodayItem[]): { minutes: number; withBreaks: number } {
  const minutes = items.reduce((sum, i) => sum + i.minutes, 0)
  return { minutes, withBreaks: minutes > 0 ? minutes + Math.floor((minutes - 1) / 60) * 10 : 0 }
}

/** The book-list year for a grade (services/curriculum_delivery.py). */
export function yearForGrade(grade: string): number | null {
  const g = grade.trim().toUpperCase()
  if (g === 'K' || g === '1') return 1
  return /^[2-8]$/.test(g) ? Number(g) : null
}

/** The saved plan for this child. `undefined` when it couldn't be read, so
 *  the caller keeps what it has. */
export async function fetchSavedToday(token: string, studentName: string): Promise<TodayPlan | null | undefined> {
  let timer: ReturnType<typeof setTimeout> | undefined
  try {
    const config = await Promise.race([
      fetchStudentConfig(token, studentName),
      new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error('timeout')), TODAY_FETCH_TIMEOUT_MS)
      }),
    ])
    return config.today ?? null
  } catch {
    return undefined
  } finally {
    clearTimeout(timer)
  }
}

/** Starts a lesson from a parent's screen, with today's saved plan. */
export async function startLesson(config: SessionConfig): Promise<void> {
  const token = useSessionStore.getState().token
  const today = token ? await fetchSavedToday(token, config.student_name) : undefined
  // Signed out while waiting: nothing to start.
  if (useSessionStore.getState().token !== token) return
  useSessionStore.getState().setSessionConfig({ ...config, today: today ?? null })
  useSessionStore.getState().startSession()
}
