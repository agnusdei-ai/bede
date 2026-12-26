/**
 * The idle limit for a PAUSED demo lesson (owner direction, PR #990).
 *
 * When a visitor has paused the lesson and nobody has touched the page for
 * the idle time, the demo signs them out the normal way (session ended on the
 * server, chat and drawing cleared) and the code screen says why. A lesson
 * that is not paused is unchanged: the demo has no general idle logout.
 *
 * The numbers are the app's own (homeschool-tutor/src/utils/idleTimeout.ts),
 * the "configured" idle time there being its built-in default: there is no
 * install-time setting for it. idleTimeout.test.ts asserts the two agree.
 */

/** Same 30 minutes as the app's idle sign-out. */
export const IDLE_TIMEOUT_MS = 30 * 60 * 1000

/** Same 90-second "still there?" warning as the app. */
export const IDLE_WARNING_MS = 90_000

/** Same 15-second check as the app, well under the warning. */
export const IDLE_CHECK_INTERVAL_MS = 15_000

export type IdleStatus = 'active' | 'warning' | 'expired'

/** Same rule as the app's idleStatus. */
export function idleStatus({ lastActiveAt, now, busy = false, timeoutMs = IDLE_TIMEOUT_MS }: {
  lastActiveAt: number
  now: number
  busy?: boolean
  timeoutMs?: number
}): IdleStatus {
  if (busy) return 'active'
  const idleFor = now - lastActiveAt
  if (idleFor >= timeoutMs) return 'expired'
  if (idleFor >= timeoutMs - IDLE_WARNING_MS) return 'warning'
  return 'active'
}
