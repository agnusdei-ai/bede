import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { answerInstrumentTask, fetchInstrumentLesson } from './api'

/** The only thing Instrument Practice ever sends is the keys played, in order:
 * no time, no length of a press, no speed (homeschool-api forbids any other field). */
describe('Instrument Practice requests', () => {
  const fetchMock = vi.fn()
  beforeEach(() => { fetchMock.mockReset().mockResolvedValue({ ok: true, json: async () => ({}) }); vi.stubGlobal('fetch', fetchMock) })
  afterEach(() => { vi.unstubAllGlobals() })

  it('an answer carries exactly phase, index and keys', async () => {
    await answerInstrumentTask('tok', 'Sam Q', 'L-1', 'your_turn', 2, ['C4', 'E4'])
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toContain('/instrument-practice/Sam%20Q/lessons/L-1/answers')
    expect(init.method).toBe('POST')
    expect(Object.keys(JSON.parse(init.body)).sort()).toEqual(['index', 'keys', 'phase'])
    expect(JSON.parse(init.body)).toEqual({ phase: 'your_turn', index: 2, keys: ['C4', 'E4'] })
  })

  it('a lesson is asked for by name only: the level comes from the saved grade', async () => {
    await fetchInstrumentLesson('tok', 'Sam')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toMatch(/\/instrument-practice\/Sam\/lesson$/)
    expect(init?.body).toBeUndefined()
  })
})
