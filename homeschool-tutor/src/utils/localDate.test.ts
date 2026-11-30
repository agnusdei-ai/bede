import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { localIsoDate } from './localDate'

describe('localIsoDate', () => {
  const realTz = process.env.TZ
  beforeEach(() => { process.env.TZ = 'America/Los_Angeles' })
  afterEach(() => { process.env.TZ = realTz })

  it('gives the device calendar date, not the UTC one, in a US evening', () => {
    // 9 pm on 30 November in Los Angeles is 05:00 on 1 December in UTC.
    const evening = new Date('2026-12-01T05:00:00Z')
    expect(evening.toISOString().slice(0, 10)).toBe('2026-12-01')
    expect(localIsoDate(evening)).toBe('2026-11-30')
  })

  it('pads the month and day', () => {
    expect(localIsoDate(new Date(2026, 0, 5, 12))).toBe('2026-01-05')
  })
})
