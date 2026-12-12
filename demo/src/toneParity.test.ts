/**
 * The tone engine in the demo is the household app's, byte for byte (owner
 * direction 2026-12-11, demo mirroring approved). Both play only tones the
 * browser makes itself, from a tap, never Bede's voice.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const app = resolve(__dirname, '../../homeschool-tutor/src')

describe('the demo tone engine is the household one', () => {
  it('is identical, and both import the same audio-session helper', () => {
    const a = readFileSync(resolve(app, 'utils/toneEngine.ts'), 'utf8')
    const d = readFileSync(resolve(__dirname, 'toneEngine.ts'), 'utf8')
    expect(d).toBe(a)
    expect(d).toMatch(/from '\.\/audioSession'/)
  })
})
