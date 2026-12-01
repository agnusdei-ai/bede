/**
 * The text-size control floats at the top right, so a keyboard user should
 * reach it first (or near first). It is rendered once, before the page
 * content, so its place in the DOM, and therefore in keyboard order, matches
 * where it sits on screen. Read from the source: a fixed box has no layout
 * for a component test to measure, and the order is what matters.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const src = readFileSync(resolve(__dirname, 'AppShell.tsx'), 'utf8')

describe('the text-size control is first in keyboard order', () => {
  it('is rendered exactly once', () => {
    expect(src.match(/<TextSizeControl \/>/g)?.length).toBe(1)
  })

  it('comes before the page content, not after it', () => {
    const control = src.indexOf('<TextSizeControl />')
    const content = src.indexOf('{ready ? children')
    expect(control).toBeGreaterThan(-1)
    expect(content).toBeGreaterThan(-1)
    expect(control).toBeLessThan(content)
  })
})
