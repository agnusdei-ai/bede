/**
 * The demo's text-size control is first in keyboard order, as the app's is
 * (homeschool-tutor/src/guards/AppShell.textSize.test.ts). Its place in the
 * DOM is what decides that, so it is read from main.tsx's own render call.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const src = readFileSync(resolve(__dirname, 'main.tsx'), 'utf8')

describe("the demo's text-size control is first in keyboard order", () => {
  it('is rendered exactly once', () => {
    expect(src.match(/<TextSizeControl \/>/g)?.length).toBe(1)
  })

  it('comes before the app, not after it', () => {
    const control = src.indexOf('<TextSizeControl />')
    const app = src.indexOf('<App />')
    expect(control).toBeGreaterThan(-1)
    expect(app).toBeGreaterThan(-1)
    expect(control).toBeLessThan(app)
  })
})
