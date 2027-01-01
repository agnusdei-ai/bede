/**
 * What the demo's Essay Studio mirrors import in place of the household
 * app's own modules (demo/src/essayParity.test.ts lists every substitution):
 * the Subject type, the two error classes the studio's screens check for, and
 * where the demo's Essay Studio routes live.
 *
 * The demo has no consent ledger (a visitor agrees on the demo's own consent
 * screen), so `ParentalConsentRequiredError` is never thrown here; it exists
 * so the mirrored screens compile unchanged.
 */
export type { Subject } from './api'

/** A request the server answered with an error status. */
export class ApiRequestError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiRequestError'
    this.status = status
  }
}

export class ParentalConsentRequiredError extends Error {
  constructor() {
    super('parental consent required')
    this.name = 'ParentalConsentRequiredError'
  }
}

/** The demo visitor's own Essay Studio routes (homeschool-api's
 * routers/essay_studio.py, `demo_router`). No student name: the student is
 * the demo session's own. The configured address may end in a slash (the
 * live demo's does), so it is stripped as api.ts's apiBase() does; left in,
 * every Essay Studio request went to "//essay-studio" and got a 404. */
export const DEMO_ESSAY_BASE = `${((import.meta.env.VITE_DEMO_API_BASE as string | undefined) ?? '').replace(/\/+$/, '')}/essay-studio/demo`

/** The demo has no server sign-out that must wait for a last save, so there is
 * nothing to remember; the save itself is sent as before. */
export function trackSaves(saves: Promise<unknown>): void {
  void saves
}
