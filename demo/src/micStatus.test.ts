/**
 * The demo shows the mic's state in words exactly as the product does
 * (micStatus.ts is mirrored byte for byte), and the demo chat wires it.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { MIC_GETTING_READY, micStatusClass, micStatusFor } from './micStatus'

const read = (p: string) => readFileSync(resolve(__dirname, p), 'utf8')

describe('the mic status line', () => {
  it('is the same module as the product app', () => {
    expect(read('./micStatus.ts')).toBe(read('../../homeschool-tutor/src/utils/micStatus.ts'))
  })

  it('says wait until the mic listens, then talk now', () => {
    expect(micStatusFor(false, false)).toBe('idle')
    expect(micStatusFor(true, false)).toBe('getting-ready')
    expect(micStatusFor(true, true)).toBe('live')
    expect(micStatusClass('idle')).not.toMatch(/mb-/)
    expect(micStatusClass('live')).toContain('font-bold')
    expect(MIC_GETTING_READY).not.toMatch(/amber/)
  })

  it('is always mounted as a live region in the demo chat', () => {
    const app = read('./App.tsx')
    expect(app).toContain('<p aria-live="polite" data-testid="mic-status" className={micStatusClass(micStatus)}>')
    expect(app).toContain(': MIC_GETTING_READY)')
  })
})
