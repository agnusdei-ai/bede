/**
 * The demo works out how a visitor answered exactly as the app does
 * (TutorRequest.input_mode): its inputMode.ts is the app's byte for byte, and
 * streamTutorChat sends the value. Kept on the session's own ledger only,
 * never in a prompt.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'

import * as app from '../../homeschool-tutor/src/utils/inputMode'
import { streamTutorChat } from './api'
import * as demo from './inputMode'

afterEach(() => vi.unstubAllGlobals())

describe('the demo works out the input mode exactly as the app does', () => {
  it('is the same file', () => {
    const appSource = readFileSync(resolve(__dirname, '../../homeschool-tutor/src/utils/inputMode.ts'), 'utf8')
    const demoSource = readFileSync(resolve(__dirname, './inputMode.ts'), 'utf8')
    expect(demoSource).toBe(appSource)
  })

  it('agrees on every case', () => {
    for (const picture of [true, false]) {
      for (const voice of [true, false]) {
        for (const typed of [true, false]) {
          expect(demo.turnInputMode({ picture, voice, typed })).toBe(app.turnInputMode({ picture, voice, typed }))
        }
      }
    }
    expect(demo.turnInputMode({ picture: false, voice: true, typed: false })).toBe('spoken')
    expect([...demo.INPUT_MODES]).toEqual([...app.INPUT_MODES])
  })
})

describe('streamTutorChat sends input_mode', () => {
  async function bodyFor(mode?: demo.InputMode | null) {
    const fetchMock = vi.fn(async () => new Response('data: {"type":"done"}\n\n', {
      status: 200, headers: { 'Content-Type': 'text/event-stream' },
    }))
    vi.stubGlobal('fetch', fetchMock)
    const config = { student_name: 'Sam', grade: '4' } as never
    for await (const _chunk of streamTutorChat('t', config, 'science' as never, [], 'hi', null, undefined, null, null, mode)) {
      // drain
    }
    const calls = fetchMock.mock.calls as unknown as Array<[string, RequestInit]>
    return JSON.parse(String(calls[0][1].body))
  }

  it.each(['typed', 'spoken', 'drawn'] as const)('sends %s', async (mode) => {
    expect((await bodyFor(mode)).input_mode).toBe(mode)
  })

  it('sends null when nothing is known', async () => {
    expect((await bodyFor()).input_mode).toBeNull()
  })
})
