// The demo's http -> https redirect (public/https-redirect.js). Runs the
// real file against a stand-in location for each case, and checks both entry
// pages load it before the app, from a file the site's CSP allows
// (script-src 'self', so never inline).
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const ROOT = resolve(__dirname, '..')
const SCRIPT = readFileSync(resolve(ROOT, 'public/https-redirect.js'), 'utf8')

function run(href: string): string | null {
  const url = new URL(href)
  let movedTo: string | null = null
  const location = {
    protocol: url.protocol, hostname: url.hostname, host: url.host,
    pathname: url.pathname, search: url.search, hash: url.hash,
    replace: (to: string) => { movedTo = to },
  }
  new Function('window', SCRIPT)({ location })
  return movedTo
}

describe('the demo moves a plain-http visit to https', () => {
  it('moves the public site, keeping the path, query and hash', () => {
    expect(run('http://agnusdei.ai/bede/')).toBe('https://agnusdei.ai/bede/')
    expect(run('http://agnusdei.ai/bede/?lang=es#top')).toBe('https://agnusdei.ai/bede/?lang=es#top')
    expect(run('http://www.agnusdei.ai/bede/tour/')).toBe('https://www.agnusdei.ai/bede/tour/')
    expect(run('http://bede.ai/bede/')).toBe('https://bede.ai/bede/')
  })

  it('leaves https, local development, test runs and other hosts alone', () => {
    for (const href of [
      'https://agnusdei.ai/bede/',
      'http://localhost:5173/',
      'http://127.0.0.1:4173/bede/',
      'http://ui/',
      'http://bede.local/',
      'http://agnusdei.ai.example.com/',
    ]) expect(run(href), href).toBeNull()
  })

  it('both entry pages load it first, as a file, and the tour copy is identical', () => {
    expect(readFileSync(resolve(ROOT, 'tour-public/https-redirect.js'), 'utf8')).toBe(SCRIPT)
    for (const page of ['index.html', 'tour/index.html']) {
      const html = readFileSync(resolve(ROOT, page), 'utf8')
      const tag = html.indexOf('<script src="./https-redirect.js"></script>')
      expect(tag, page).toBeGreaterThan(-1)
      expect(tag, page).toBeLessThan(html.indexOf('type="module"'))
    }
  })
})
