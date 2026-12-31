import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { publicDemoLastDay } from './publicDemoBeta'

// Static pages cannot import the closing date (publicDemoBeta.ts, held equal to
// the server's core/public_demo_beta.py by publicDemoBeta.test.tsx), so they
// fail here when they disagree with it.
const root = join(__dirname, '../..')
// Inline tags go too, so "ends <strong>January 15, 2027</strong>" is read as
// one claim. Other tags stay: a meta description lives inside one.
const read = (path: string) => readFileSync(join(root, path), 'utf8')
  .replace(/&nbsp;/g, ' ')
  .replace(/<\/?(?:strong|em|b|i|span|a|time)\b[^>]*>/g, '')
  .replace(/\s+/g, ' ')
const english = publicDemoLastDay('en-US')
const spanish = publicDemoLastDay('es')

const pages = [
  'site/index.html',
  ...readdirSync(join(root, 'site'), { withFileTypes: true })
    .filter(entry => entry.isDirectory() && entry.name !== 'assets')
    .map(entry => `site/${entry.name}/index.html`),
  'site/llms.txt', 'demo/index.html', 'demo/public/launch.html', 'demo/public/privacy.html',
  'license-server/src/routes/storefront.ts', 'README.md', 'demo/README.md', 'demo/DEMO_SCRIPT.md',
  'docs/DEMO_HOSTING.md', 'docs/marketing/BETA_ONBOARDING.md',
  'docs/marketing/membership-pricing.html', 'docs/marketing/one-environment.html',
]
// "ends / open through / free demo through / until <Month day, year>", in any case.
const claims = /(?:demo(?: beta)? ends(?: on)?|open through|demo through|\buntil) ([a-z]+ \d{1,2}, \d{4})/gi
const spanishClaims = /(?:hasta|termina)(?: el)? (\d{1,2} de [a-z]+ de \d{4})/gi

describe('the public demo closing date', () => {
  it('is the Central calendar day in both languages', () => {
    expect(english).toBe('January 15, 2027')
    expect(spanish).toBe('15 de enero de 2027')
  })

  it('reads a claim in any case and across inline tags', () => {
    const sample = 'Demo beta ends <strong>March&nbsp;1, 2027</strong>.'.replace(/&nbsp;/g, ' ').replace(/<\/?strong>/g, '')
    expect([...sample.matchAll(claims)].map(match => match[1])).toEqual(['March 1, 2027'])
  })

  it.each(pages)('%s names it and no other', path => {
    const text = read(path)
    expect(text).toContain(english)
    for (const [, date] of text.matchAll(claims)) expect(date).toBe(english)
  })

  it('is on the Spanish privacy page', () => {
    const text = read('demo/public/privacy.es.html')
    expect(text).toContain(`abierta hasta el ${spanish}`)
    for (const [, date] of text.matchAll(spanishClaims)) expect(date).toBe(spanish)
  })
})
