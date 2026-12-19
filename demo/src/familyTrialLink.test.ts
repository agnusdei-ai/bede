import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

// A family must be able to get a license without anyone issuing it by hand:
// the website's family offer links to the license server's trial page, which
// emails a key automatically. The inquiry form emails the owner, so it stays
// for co-ops only. The offer states the trial's real terms (30 days, up to six
// children, no card, what happens at the end) and never implies paid checkout.

const TRIAL_PAGE = 'https://licensing.agnusdei.ai/'
const root = join(__dirname, '../..')
const mount = (path: string) => {
  document.documentElement.innerHTML = readFileSync(join(root, path), 'utf8')
}

describe('family trial link on the website', () => {
  it.each(['site/index.html', 'site/homeschool/index.html'])(
    '%s sends families to the trial page with its real terms',
    path => {
      mount(path)
      const offer = [...document.querySelectorAll('#family-trial article')]
        .find(article => article.querySelector('h3')?.textContent?.includes('Homeschooling families'))!
      const trial = offer.querySelector(`a[href="${TRIAL_PAGE}"]`)
      expect(trial?.textContent).toContain('Start your 30-day free trial')
      const terms = offer.textContent!.replace(/\s+/g, ' ')
      expect(terms).toContain('30-day free trial for up to six children, with no card')
      expect(terms).toContain('lessons stop until a license is applied')
      expect(terms).toContain('Paid membership is not open yet')
      expect(terms).not.toMatch(/subscribe|checkout|\$\d/i)
      expect(offer.querySelector('a[href="/inquire/?audience=homeschool"]')?.textContent).toContain('co-op')
    },
  )

  it('the homeschool page leads with the trial, not the inquiry form', () => {
    mount('site/homeschool/index.html')
    for (const selector of ['.classical-actions', '#membership-title']) {
      const scope = selector.startsWith('#')
        ? document.querySelector(selector)!.parentElement!
        : document.querySelector(selector)!
      expect(scope.querySelector(`a[href="${TRIAL_PAGE}"]`)).not.toBeNull()
      expect(scope.querySelector('a[href="/inquire/?audience=homeschool"]')).toBeNull()
    }
  })
})
