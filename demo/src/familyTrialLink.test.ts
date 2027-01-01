import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const contact = '/inquire/?audience=homeschool'
const mount = (path: string) => {
  document.documentElement.innerHTML = readFileSync(join(__dirname, '../..', path), 'utf8')
}

describe('family contact links while trials and purchase are closed', () => {
  it.each(['site/index.html', 'site/homeschool/index.html'])(
    '%s says trials are not open and links families to the inquiry form',
    path => {
      mount(path)
      const section = document.querySelector('#family-trial')!
      const offer = [...section.querySelectorAll('article')]
        .find(article => article.querySelector('h3')?.textContent?.includes('Homeschooling families'))!
      const links = [...offer.querySelectorAll(`a[href="${contact}"]`)].map(a => a.textContent)
      expect(links.some(text => text!.includes('Contact us about Bede'))).toBe(true)
      expect(offer.querySelector('a[href="/inquire/?audience=coop"]')?.textContent).toContain('co-op')
      // The membership prices sit outside the article on the homeschool page.
      const terms = section.textContent!.replace(/\s+/g, ' ')
      expect(terms).toContain('Free trials and online purchase are not open yet.')
      expect(document.body.innerHTML).not.toMatch(/30 days at no charge|trial details|licensing\.agnusdei\.ai/i)
      expect(terms).toContain('up to six children')
      expect(terms).toContain('$449 a month')
      expect(terms).toContain('$4,849.20 a year')
      expect(terms).not.toMatch(/no card|lessons stop|paid membership is not open|subscribe|checkout/i)
    },
  )

  it('keeps the demo and links to the inquiry form in the homeschool hero', () => {
    mount('site/homeschool/index.html')
    const actions = document.querySelector('.classical-hero .classical-actions')!
    expect(actions.querySelector('a[href="/bede/"]')).not.toBeNull()
    expect(actions.querySelector(`a[href="${contact}"]`)?.textContent).toContain('Contact us about Bede')
  })
})
