import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../i18n'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import BackupStatusNotice from './BackupStatusNotice'

const answer = (body: unknown, status = 200) =>
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: status === 200, status, json: async () => body }))

afterEach(() => { cleanup(); vi.unstubAllGlobals(); void i18n.changeLanguage('en') })

describe('BackupStatusNotice', () => {
  it('says plainly when backup setup is incomplete', async () => {
    answer({ state: 'incomplete', setup_type: null, last_backup_at: null })
    render(<BackupStatusNotice token="tok" />)
    const card = await screen.findByTestId('backup-status')
    expect(card.dataset.backup).toBe('incomplete')
    expect(card.textContent).toContain('Backup setup incomplete')
    expect(card.textContent).toContain(en.backupStatus.incomplete.next)
    expect(fetch).toHaveBeenCalledWith('/api/admin/backup-status', expect.anything())
  })

  it('never calls a this-computer-only backup recovery', async () => {
    answer({ state: 'this_computer_only', last_backup_at: '2026-12-06T10:00:00+00:00' })
    render(<BackupStatusNotice token="tok" />)
    const text = (await screen.findByTestId('backup-status')).textContent ?? ''
    expect(text).toContain('on this computer only')
    expect(text).toContain('not against a failed or lost computer')
    expect(text).not.toMatch(/checked that it restores/)
  })

  it('reports a checked backup with its date and that there is no schedule yet', async () => {
    answer({ state: 'configured', last_backup_at: '2026-12-06T10:00:00+00:00' })
    render(<BackupStatusNotice token="tok" />)
    const text = (await screen.findByTestId('backup-status')).textContent ?? ''
    expect(text).toContain('2026')
    expect(text).toContain('checked that it restores')
    expect(text).toContain('does not make backups on a schedule yet')
  })

  it('keeps the last checked backup and shows a later failed attempt on its own line', async () => {
    answer({ state: 'configured', last_backup_at: '2026-12-01T10:00:00+00:00',
             failed_attempt_at: '2026-12-06T10:00:00+00:00' })
    render(<BackupStatusNotice token="tok" />)
    const card = await screen.findByTestId('backup-status')
    expect(card.dataset.backup).toBe('configured')
    expect(card.textContent).toContain('checked that it restores')
    const line = screen.getByTestId('backup-failed-attempt').textContent ?? ''
    expect(line).toContain("didn't pass its check")
    expect(line).toContain('6')
  })

  it('shows no attempt line when the latest attempt passed', async () => {
    answer({ state: 'configured', last_backup_at: '2026-12-06T10:00:00+00:00', failed_attempt_at: null })
    render(<BackupStatusNotice token="tok" />)
    await screen.findByTestId('backup-status')
    expect(screen.queryByTestId('backup-failed-attempt')).toBeNull()
  })

  it.each([[{ state: 'all_good' }], [{}]])('shows nothing it cannot read: %o', async (body) => {
    answer(body)
    const { container } = render(<BackupStatusNotice token="tok" />)
    await new Promise((r) => setTimeout(r, 0))
    expect(container.textContent).toBe('')
  })

  it('shows nothing when the status cannot be fetched', async () => {
    answer({}, 500)
    const { container } = render(<BackupStatusNotice token="tok" />)
    await new Promise((r) => setTimeout(r, 0))
    expect(container.textContent).toBe('')
  })

  it('has the same messages in Spanish', () => {
    for (const k of ['incomplete', 'limited', 'configured'] as const) {
      expect(Object.keys(es.backupStatus[k]).sort()).toEqual(Object.keys(en.backupStatus[k]).sort())
    }
    expect(es.backupStatus.failedAttempt).toContain('{{date}}')
    expect(es.backupStatus.limited.what).toContain('{{date}}')
  })
})
