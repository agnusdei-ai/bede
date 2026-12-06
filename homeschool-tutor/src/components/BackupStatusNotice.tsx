import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { HardDrive } from 'lucide-react'
import { fetchBackupStatus, type BackupStatus } from '../services/api'

/**
 * Parent Setup only. Says whether backups are set up, written by the backup
 * setup wizard that runs on this computer (scripts/backup_wizard/). Until a
 * backup has gone to a separate drive or folder and passed the full restore
 * check it reads "Backup setup incomplete", or says the backup is on this
 * computer only. It never claims more than the wizard recorded, and there is
 * no automatic schedule yet, so it gives the date of the last backup and how
 * to make a newer one. Shows nothing when the status cannot be read.
 */
export default function BackupStatusNotice({ token }: { token: string }) {
  const { t, i18n } = useTranslation()
  const [status, setStatus] = useState<BackupStatus | null>(null)

  useEffect(() => {
    let live = true
    fetchBackupStatus(token).then((s) => { if (live) setStatus(s) })
    return () => { live = false }
  }, [token])

  if (!status) return null
  const key = status.state === 'configured' ? 'configured'
    : status.state === 'this_computer_only' ? 'limited' : 'incomplete'
  const date = status.lastBackupAt
    ? new Date(status.lastBackupAt).toLocaleDateString(i18n.language, { dateStyle: 'long' })
    : ''
  return (
    <section
      data-testid="backup-status"
      data-backup={key}
      className={`rounded-2xl border px-4 py-3 text-sm text-navy-700 ${
        key === 'configured' ? 'border-parchment-200 bg-white' : 'border-gold-300 bg-parchment-50'}`}
    >
      <h2 className="flex items-center gap-2 font-semibold text-navy-800">
        <HardDrive className="h-4 w-4" aria-hidden="true" />
        {t(`backupStatus.${key}.title`)}
      </h2>
      <p className="mt-1">{t(`backupStatus.${key}.what`, { date })}</p>
      <p className="mt-1 text-navy-600">{t(`backupStatus.${key}.next`)}</p>
    </section>
  )
}
