/**
 * The device's hour at session start travels with each tutor turn
 * (TutorRequest.local_hour) so a Catholic family's Angelus hours can be told
 * apart from the three coarse time-of-day buckets. Older callers that pass
 * nothing send null, which the server treats as "no hour sent".
 */
import { afterEach, describe, expect, it, vi } from 'vitest'

import { streamTutorChat } from './api'
import { deriveLocalHour } from '../store/sessionStore'
import type { SessionConfig, Subject } from '../types'

const CONFIG = { student_name: 'Ada', grade: '4', subjects: [] } as unknown as SessionConfig

function ok(): Response {
  const bytes = new TextEncoder().encode('data: {"type":"done"}\n')
  let sent = false
  return {
    ok: true, status: 200,
    body: { getReader: () => ({
      read: async () => (sent ? { done: true, value: undefined } : ((sent = true), { done: false, value: bytes })),
      cancel: async () => {},
    }) },
  } as unknown as Response
}

async function bodyFor(...extra: unknown[]): Promise<Record<string, unknown>> {
  const fetchMock = vi.fn(async () => ok())
  vi.stubGlobal('fetch', fetchMock)
  const gen = (streamTutorChat as any)('t', CONFIG, 'morning_time' as Subject, [], '[START]', undefined, undefined,
    'afternoon', '2026-12-20', 's', 600, null, ...extra)
  for await (const c of gen) void c
  return JSON.parse((fetchMock.mock.calls[0] as unknown as [string, { body: string }])[1].body)
}

afterEach(() => vi.unstubAllGlobals())

describe('local_hour', () => {
  it('is the device hour, read from a Date', () => {
    expect(deriveLocalHour(new Date(2026, 11, 20, 12, 5))).toBe(12)
    expect(deriveLocalHour(new Date(2026, 11, 20, 0, 5))).toBe(0)
  })
  it('is sent when given and null when not', async () => {
    expect((await bodyFor(12)).local_hour).toBe(12)
    expect((await bodyFor()).local_hour).toBeNull()
  })
})
