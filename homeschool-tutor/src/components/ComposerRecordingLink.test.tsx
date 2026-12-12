import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import i18n from '../i18n'
import ComposerRecordingLink from './ComposerRecordingLink'

const REC = { url: 'https://commons.wikimedia.org/wiki/File:X.ogg', host: 'commons.wikimedia.org', licence: 'CC0 1.0', performer: 'A. Player', work_title: 'Sample Suite' }
afterEach(cleanup)

describe('ComposerRecordingLink', () => {
  it('is a plain new-tab link with the host and licence stated', () => {
    i18n.changeLanguage('en')
    render(<ComposerRecordingLink recording={REC} />)
    const a = screen.getByRole('link')
    expect(a.getAttribute('target')).toBe('_blank')
    expect(a.getAttribute('rel')).toBe('noopener noreferrer')
    expect(a.className).toContain('min-h-[44px]')
    expect(screen.getByTestId('composer-recording').textContent).toContain('commons.wikimedia.org')
    expect(screen.getByTestId('composer-recording').textContent).toContain('CC0 1.0')
  })
  it('shows nothing for no recording or an address that is not https', () => {
    const { container, rerender } = render(<ComposerRecordingLink recording={null} />)
    expect(container.innerHTML).toBe('')
    rerender(<ComposerRecordingLink recording={{ ...REC, url: 'http://commons.wikimedia.org/wiki/File:X.ogg' }} />)
    expect(container.innerHTML).toBe('')
    rerender(<ComposerRecordingLink recording={{ ...REC, url: 'javascript:alert(1)' }} />)
    expect(container.innerHTML).toBe('')
  })
})
