/**
 * The demo and the app agree on what a pause is: the same stream chunk type and
 * the same Pause / Resume button and notice styles. homeschool-api/tests/test_pause_request.py
 * checks both against the server's own constants.
 */
import { describe, expect, it } from 'vitest'

import * as demo from './lessonPause'

describe('lesson pause parity', () => {
  it('exports the same names and values as the app', async () => {
    const app = await import('../../homeschool-tutor/src/utils/lessonPause')
    expect(Object.keys(demo).sort()).toEqual(Object.keys(app).sort())
    for (const paused of [false, true]) {
      expect(demo.pauseToggleClass(paused)).toBe(app.pauseToggleClass(paused))
      expect(demo.pausedNoticeClass(paused)).toBe(app.pausedNoticeClass(paused))
    }
    expect(demo.PAUSE_CHUNK_TYPE).toBe(app.PAUSE_CHUNK_TYPE)
  })
})
