/** The demo's paused-lesson idle limit uses the app's own numbers and rule. */
import { describe, expect, it } from 'vitest'

import * as demo from './idleTimeout'

describe('demo/app idle parity', () => {
  it('uses the same numbers as the app', async () => {
    const app = await import('../../homeschool-tutor/src/utils/idleTimeout')
    for (const k of ['IDLE_TIMEOUT_MS', 'IDLE_WARNING_MS', 'IDLE_CHECK_INTERVAL_MS'] as const) {
      expect(demo[k], k).toBe(app[k])
    }
  })

  it('reads idleness the same way as the app', async () => {
    const app = await import('../../homeschool-tutor/src/utils/idleTimeout')
    for (const idleFor of [0, 60_000, demo.IDLE_TIMEOUT_MS - demo.IDLE_WARNING_MS, demo.IDLE_TIMEOUT_MS - 1, demo.IDLE_TIMEOUT_MS]) {
      for (const busy of [false, true]) {
        const args = { lastActiveAt: 0, now: idleFor, busy }
        expect(demo.idleStatus(args)).toBe(app.idleStatus(args))
      }
    }
  })
})
