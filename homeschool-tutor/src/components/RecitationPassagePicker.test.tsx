/**
 * The passage picker lists the plays' speeches and the Sonnets apart, names
 * a sonnet by its number (never "Act 0"), and links to the open text the
 * passage comes from.
 */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import RecitationPassagePicker from './RecitationPassagePicker'

const PASSAGES = [
  { id: 'over_hill', title: 'Over hill, over dale', play: "A Midsummer Night's Dream", speaker: 'A Fairy',
    act: 2, scene: 1, lines: 12, note: '', kind: 'speech',
    sources: [{ name: 'MIT Shakespeare (Moby edition)', url: 'https://shakespeare.mit.edu/midsummer/midsummer.2.1.html#2' }] },
  { id: 'sonnet_18', title: "Sonnet 18: Shall I compare thee to a summer's day", play: 'Sonnets', speaker: 'The poet',
    act: 0, scene: 18, lines: 14, note: '', kind: 'sonnet',
    sources: [{ name: 'MIT Shakespeare (Moby edition)', url: 'https://shakespeare.mit.edu/Poetry/sonnet.XVIII.html' }] },
]

beforeEach(() => {
  i18n.changeLanguage('en')
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ default: 'over_hill', passages: PASSAGES }))))
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('RecitationPassagePicker', () => {
  it('groups the sonnets apart from the plays', async () => {
    render(<RecitationPassagePicker token="t" grade="10" value="" onChange={() => {}} />)
    await waitFor(() => expect(screen.getByRole('option', { name: /Sonnet 18/ })).toBeTruthy())
    const groups = [...document.querySelectorAll('optgroup')].map((g) => g.getAttribute('label'))
    expect(groups).toEqual(['Speeches and songs from the plays', 'Sonnets'])
  })

  it('names a sonnet by its number and links to the open text', async () => {
    render(<RecitationPassagePicker token="t" grade="10" value="sonnet_18" onChange={() => {}} />)
    await waitFor(() => expect(screen.getByText(/Shakespeare's Sonnet 18: 14 lines/)).toBeTruthy())
    expect(screen.queryByText(/Act 0/)).toBeNull()
    const link = screen.getByRole('link', { name: /Read the sonnet/ })
    expect(link.getAttribute('href')).toBe('https://shakespeare.mit.edu/Poetry/sonnet.XVIII.html')
    expect(link.getAttribute('rel')).toContain('noopener')
  })

  it('links a speech to its whole scene', async () => {
    render(<RecitationPassagePicker token="t" grade="10" value="" onChange={() => {}} />)
    const link = await screen.findByRole('link', { name: /Read the whole scene/ })
    expect(link.getAttribute('href')).toBe('https://shakespeare.mit.edu/midsummer/midsummer.2.1.html#2')
  })
  it('never renders a link that is not https', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({
      default: 'x', passages: [{ ...PASSAGES[0], id: 'x', sources: [{ name: 'bad', url: 'javascript:alert(1)' }] }],
    }))))
    render(<RecitationPassagePicker token="t" grade="10" value="" onChange={() => {}} />)
    await waitFor(() => expect(screen.getByText(/A Fairy/)).toBeTruthy())
    expect(screen.queryByRole('link')).toBeNull()
  })
})
