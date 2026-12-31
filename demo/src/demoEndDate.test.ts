import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { publicDemoLastDay } from './publicDemoBeta'

// Static pages cannot import the closing date (publicDemoBeta.ts, held equal to
// the server's core/public_demo_beta.py by publicDemoBeta.test.tsx), so they
// fail here when they disagree with it.
const root = join(__dirname, '../..')
const read = (path: string) => readFileSync(join(root, path), 'utf8').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ')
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
// "ends / open through / free demo through <Month day, year>"
const claims = /(?:demo(?: beta)? ends|open through|demo through) ([A-Z][a-z]+ \d{1,2}, \d{4})/g

describe('the public demo closing date', () => {
  it('is the Central calendar day in both languages', () => {
    expect(english).toBe('January 15, 2027')
    expect(spanish).toBe('15 de enero de 2027')
  })

  it.each(pages)('%s names it and no other', path => {
    const text = read(path)
    expect(text).toContain(english)
    for (const [, date] of text.matchAll(claims)) expect(date).toBe(english)
  })

  it('is on the Spanish privacy page', () => {
    expect(read('demo/public/privacy.es.html')).toContain(`abierta hasta el ${spanish}`)
  })
})
