/**
 * The login screen's illuminated page is one design in two apps (owner
 * choice 2026-11-29). The demo's copy must be the app's file, unchanged, so
 * the two login screens cannot drift apart; the tight trademark mark is the
 * same in both.
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const app = resolve(__dirname, '../../homeschool-tutor/src')
const read = (path: string) => readFileSync(path, 'utf8')

describe('the illuminated login page', () => {
  it('is the app component, byte for byte', () => {
    expect(read(join(__dirname, 'IlluminatedPage.tsx'))).toBe(read(join(app, 'components/IlluminatedPage.tsx')))
  })

  it('sets the trademark mark the same way in both apps', () => {
    const sup = (src: string) => src.match(/export function TrademarkSup\(\) \{[\s\S]*?\n\}/)?.[0]
    const demoSup = sup(read(join(__dirname, 'BedeMark.tsx')))
    expect(demoSup).toBeTruthy()
    expect(demoSup).toBe(sup(read(join(app, 'components/BedeMark.tsx'))))
  })

  it('is what both login screens render', () => {
    expect(read(join(__dirname, 'App.tsx'))).toContain('<IlluminatedPage width="max-w-sm">')
    expect(read(join(app, 'pages/Login.tsx'))).toContain('<IlluminatedPage>')
  })
})
