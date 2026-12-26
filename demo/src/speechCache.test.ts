import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { MAX_AHEAD } from './speechCache'
import { PREFETCH_AHEAD } from './speechPieces'

describe('speechCache.ts is the app\'s file, byte for byte', () => {
  it('is identical, and names no storage', () => {
    const demo = readFileSync(join(process.cwd(), 'src/speechCache.ts'), 'utf8')
    const app = readFileSync(join(process.cwd(), '../homeschool-tutor/src/utils/speechCache.ts'), 'utf8')
    expect(demo).toBe(app)
    const code = demo.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '')
    expect(code).not.toMatch(/localStorage|sessionStorage|indexedDB|caches\.|serviceWorker|fetch\(|sendBeacon/)
  })
  it('starts at the read-ahead the pieces file names', () => {
    expect(MAX_AHEAD).toBe(PREFETCH_AHEAD)
  })
})
