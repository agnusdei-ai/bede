import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import BackupNotice from './BackupNotice'

const answer = (body: unknown, status = 200) =>
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: status === 200, status, json: async () => body }))
const state = (backup: string, kit: string, last_backup: string | null = null) =>
  ({ applies: true, backup, kit, last_backup })
const n = en.backupNotice

afterEach(() => { cleanup(); vi.unstubAllGlobals(); void i18n.changeLanguage('en') })

describe('BackupNotice', () => {
  it.each([
    [state('unknown', 'confirmed'), [n.unknown, n.next], [n.unconfirmed, n.noKit]],
    [state('recent', 'unconfirmed', '2026-12-20T15:00:00+00:00'), [n.unconfirmed, n.next], [n.unknown]],
    [state('unknown', 'unconfirmed'), [n.unknown, n.unconfirmed, n.next], [n.noKit]],
    [state('unknown', 'none'), [n.noKit, n.noKitNext], [n.unknown, n.next]],
    [state('recent', 'unknown', '2026-12-20T15:00:00+00:00'), [n.kitUnread, n.kitUnreadNext], [n.next]],
    [state('old', 'confirmed', '2026-12-01T15:00:00+00:00'), ['December 1, 2026', 'work done since then would be lost', n.next], [n.unknown]],
  ])('says what is at risk and the one thing to do: %o', async (body, shown, absent) => {
    answer(body)
    render(<BackupNotice token="tok" />)
    const text = (await screen.findByTestId('backup-notice')).textContent ?? ''
    for (const words of shown) expect(text).toContain(words)
    for (const words of absent) expect(text).not.toContain(words)
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it.each([
    [state('recent', 'confirmed', '2026-12-20T15:00:00+00:00')],
    [{ applies: false }],
  ])('shows nothing when there is nothing to do: %o', async (body) => {
    answer(body)
    const { container } = render(<BackupNotice token="tok" />)
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    await Promise.resolve()
    expect(container.innerHTML).toBe('')
  })

  it.each([[{}, 403], [{}, 500], [{ surprise: 1 }, 200]])('says so when it could not check: %o %i', async (body, code) => {
    answer(body, code)
    render(<BackupNotice token="tok" />)
    expect((await screen.findByTestId('backup-notice')).textContent).toContain(n.failed)
  })

  it('has every line in Spanish too', async () => {
    expect(Object.keys(es.backupNotice).sort()).toEqual(Object.keys(n).sort())
    await i18n.changeLanguage('es')
    answer(state('old', 'confirmed', '2026-12-01T15:00:00+00:00'))
    render(<BackupNotice token="tok" />)
    const text = (await screen.findByTestId('backup-notice')).textContent ?? ''
    expect(text).toContain('1 de diciembre de 2026')
    expect(text).toContain(es.backupNotice.next)
    expect(JSON.stringify([n, es.backupNotice])).not.toContain('—')
  })
})
