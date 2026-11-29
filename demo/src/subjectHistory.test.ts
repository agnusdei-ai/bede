/**
 * Two live-demo defects from 2026-11-29 (owner screenshots):
 * - Essay Studio answered "isn't available" on every subject because its
 *   address kept the configured base's trailing slash ("//essay-studio").
 * - Living Books opened by carrying on the Morning Time prayer, because the
 *   demo sent every subject's messages with each turn.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'

import { historyFor } from './App'

afterEach(() => { vi.unstubAllEnvs(); vi.resetModules() })

describe('the demo Essay Studio address', () => {
  it('has no doubled slash when the configured base ends in one', async () => {
    vi.stubEnv('VITE_DEMO_API_BASE', 'https://bede-demo-api.onrender.com/')
    vi.resetModules()
    const { DEMO_ESSAY_BASE } = await import('./essayShared')
    expect(DEMO_ESSAY_BASE).toBe('https://bede-demo-api.onrender.com/essay-studio/demo')
  })

  it('is unchanged when the base has no trailing slash', async () => {
    vi.stubEnv('VITE_DEMO_API_BASE', 'https://api.example.org')
    vi.resetModules()
    const { DEMO_ESSAY_BASE } = await import('./essayShared')
    expect(DEMO_ESSAY_BASE).toBe('https://api.example.org/essay-studio/demo')
  })
})

describe('the history sent with a turn', () => {
  const messages = [
    { id: '1', role: 'assistant' as const, content: 'Let us begin with a prayer.', subject: 'morning_time' as const },
    { id: '2', role: 'user' as const, content: 'Amen.', subject: 'morning_time' as const },
    { id: '3', role: 'system' as const, content: 'note', subject: 'living_books' as const },
    { id: '4', role: 'assistant' as const, content: 'What happened to Laura?', subject: 'living_books' as const },
    { id: '5', role: 'user' as const, content: 'an old message with no subject' },
  ]

  it('is only the current subject, so a new subject starts fresh', () => {
    expect(historyFor(messages, 'living_books')).toEqual([{ role: 'assistant', content: 'What happened to Laura?' }])
    expect(historyFor(messages, 'history')).toEqual([])
  })

  it('keeps a subject\'s own earlier talk when the child comes back to it', () => {
    expect(historyFor(messages, 'morning_time').map((m) => m.content)).toEqual(['Let us begin with a prayer.', 'Amen.'])
  })
})
