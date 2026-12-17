/** Mirror of homeschool-tutor/src/services/localHour.test.ts for the demo's api.ts. */
import { afterEach, describe, expect, it, vi } from 'vitest'

import { streamTutorChat, deriveLocalHour } from './api'
import type { SessionConfig, Subject } from './api'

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
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const gen = (streamTutorChat as any)('t', CONFIG, 'morning_time' as Subject, [], '[START]', null, undefined,
    'afternoon', null, ...extra)
  for await (const c of gen) void c
  return JSON.parse((fetchMock.mock.calls[0] as unknown as [string, { body: string }])[1].body)
}

afterEach(() => vi.unstubAllGlobals())

describe('local_hour', () => {
  it('is the device hour, read from a Date', () => {
    expect(deriveLocalHour(new Date(2026, 11, 20, 18, 5))).toBe(18)
  })
  it('is sent when given and null when not', async () => {
    expect((await bodyFor(12)).local_hour).toBe(12)
    expect((await bodyFor()).local_hour).toBeNull()
  })
})
