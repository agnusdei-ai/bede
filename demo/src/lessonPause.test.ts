/**
 * The demo and the app agree on what a pause is: the same resume sentinel and
 * the same stream chunk type. homeschool-api/tests/test_pause_request.py
 * checks both against the server's own constants.
 */
import { describe, expect, it } from 'vitest'

import * as demo from './lessonPause'

describe('lesson pause parity', () => {
  it('exports the same names and values as the app', async () => {
    const app = await import('../../homeschool-tutor/src/utils/lessonPause')
    expect(Object.keys(demo).sort()).toEqual(Object.keys(app).sort())
    expect(demo.RESUME_SENTINEL).toBe(app.RESUME_SENTINEL)
    expect(demo.PAUSE_CHUNK_TYPE).toBe(app.PAUSE_CHUNK_TYPE)
  })
})
