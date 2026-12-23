import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const trialPage = 'https://licensing.agnusdei.ai/'
const mount = (path: string) => {
  document.documentElement.innerHTML = readFileSync(join(__dirname, '../..', path), 'utf8')
}

describe('family trial links', () => {
  it.each(['site/index.html', 'site/homeschool/index.html'])(
    '%s links families to trial details and keeps co-op onboarding separate',
    path => {
      mount(path)
      const section = document.querySelector('#family-trial')!
      const offer = [...section.querySelectorAll('article')]
        .find(article => article.querySelector('h3')?.textContent?.includes('Homeschooling families'))!
      expect(offer.querySelector(`a[href="${trialPage}"]`)?.textContent).toContain('View trial details')
      expect(offer.querySelector('a[href="/inquire/?audience=homeschool"]')?.textContent).toContain('co-op')
      // The membership prices sit outside the article on the homeschool page.
      const terms = section.textContent!.replace(/\s+/g, ' ')
      expect(terms).toContain('30 days at no charge')
      expect(terms).toContain('up to six children')
      expect(terms).toContain('$1,999 a year')
      expect(terms).toContain('$2,599 a year')
      expect(terms).not.toMatch(/no card|lessons stop|paid membership is not open|subscribe|checkout/i)
    },
  )

  it('keeps the demo and links to trial details in the homeschool hero', () => {
    mount('site/homeschool/index.html')
    const actions = document.querySelector('.classical-hero .classical-actions')!
    expect(actions.querySelector('a[href="/bede/"]')).not.toBeNull()
    expect(actions.querySelector(`a[href="${trialPage}"]`)?.textContent).toContain('View trial details')
    expect(actions.querySelector('a[href="/inquire/?audience=homeschool"]')).toBeNull()
  })
})
