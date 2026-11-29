import { describe, expect, it } from 'vitest'
import { SAVING_ROLES, savingEnabled, segmentMessages } from './lessonSaving'

const at = new Date('2026-11-29T10:00:00Z')

describe('savingEnabled', () => {
  it('is on only when the setting is explicitly true, for a parent or child', () => {
    expect(SAVING_ROLES).toEqual(['parent', 'child'])
    expect(savingEnabled({ save_lesson_conversations: true }, 'child')).toBe(true)
    expect(savingEnabled({ save_lesson_conversations: true }, 'parent')).toBe(true)
    expect(savingEnabled({ save_lesson_conversations: true }, 'educator')).toBe(false)
    expect(savingEnabled({ save_lesson_conversations: false }, 'child')).toBe(false)
    expect(savingEnabled({}, 'child')).toBe(false)
    expect(savingEnabled(null, 'child')).toBe(false)
  })
})

describe('segmentMessages', () => {
  it('keeps what the child and Bede said, and nothing else', () => {
    const out = segmentMessages([
      { id: 'a', role: 'user', content: '[START]', timestamp: at },
      { id: 'b', role: 'assistant', content: 'Hello there', timestamp: at },
      { id: 'c', role: 'system', content: '✅ Moving to Math', timestamp: at },
      { id: 'd', role: 'user', content: '  ', timestamp: at },
      { id: 'streaming-response', role: 'assistant', content: 'half a sen', timestamp: at },
      { id: 'e', role: 'user', content: '[CONTINUE]', timestamp: at },
      { id: 'f', role: 'assistant', content: '', timestamp: at, visualAid: { title: 'The Angelus', creator: 'Millet', year: '1859' } },
      { id: 'g', role: 'user', content: 'I see a field', timestamp: at },
    ], 0)
    expect(out).toEqual([
      { role: 'assistant', content: 'Hello there', timestamp: at.toISOString() },
      { role: 'assistant', content: '[Showed a picture: "The Angelus" by Millet (1859)]', timestamp: at.toISOString() },
      { role: 'user', content: 'I see a field', timestamp: at.toISOString() },
    ])
  })

  it('starts from the given index, and from the start if the index is stale', () => {
    const msgs = [
      { id: 'a', role: 'assistant' as const, content: 'one', timestamp: at },
      { id: 'b', role: 'user' as const, content: 'two', timestamp: at },
    ]
    expect(segmentMessages(msgs, 1).map((m) => m.content)).toEqual(['two'])
    expect(segmentMessages(msgs, 9).map((m) => m.content)).toEqual(['one', 'two'])
  })
})
