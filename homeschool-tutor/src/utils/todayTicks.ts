/**
 * The child's ticks on a parent's own activities. Kept on this device only,
 * for one date: no name (a fingerprint), no title, no network call, and
 * nothing is recorded anywhere else.
 */
import { fingerprint } from './chatDraft'

export const TICKS_KEY = 'bede-today-ticks'

interface Stored {
  date: string
  ticks: Record<string, string[]>
}

function read(date: string): Stored {
  const empty: Stored = { date, ticks: {} }
  try {
    const d = JSON.parse(localStorage.getItem(TICKS_KEY) ?? 'null') as Partial<Stored> | null
    return d && d.date === date && d.ticks && typeof d.ticks === 'object' ? { date, ticks: d.ticks } : empty
  } catch {
    return empty
  }
}

export function readTicks(date: string, student: string): string[] {
  const ids = read(date).ticks[fingerprint(student)]
  return Array.isArray(ids) ? ids.filter((i) => typeof i === 'string') : []
}

/** Returns the ticks after the change, saved or not. */
export function setTick(date: string, student: string, id: string, done: boolean): string[] {
  const others = readTicks(date, student).filter((i) => i !== id)
  const next = done ? [...others, id] : others
  const stored = read(date)
  stored.ticks[fingerprint(student)] = next
  try {
    localStorage.setItem(TICKS_KEY, JSON.stringify(stored))
  } catch {
    // Blocked storage: the tick lasts while the list is open.
  }
  return next
}
