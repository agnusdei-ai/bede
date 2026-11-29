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
 * the demo session's own. */
export const DEMO_ESSAY_BASE = `${(import.meta.env.VITE_DEMO_API_BASE as string | undefined) ?? ''}/essay-studio/demo`
