/**
 * Today's date on this device's own calendar, as YYYY-MM-DD, for a date
 * field's default and its `max`.
 *
 * Never `toISOString().slice(0, 10)`: that is the date in UTC, which in a US
 * evening is already tomorrow, so a teacher's form defaulted to tomorrow and
 * allowed a date that has not happened yet. One helper, so the four forms
 * that need it cannot drift apart again.
 */
export function localIsoDate(now: Date = new Date()): string {
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}
