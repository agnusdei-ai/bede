import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ShieldAlert } from 'lucide-react'
import { fetchBackupStatus, type BackupStatus } from '../services/backupStatus'

/**
 * Parent Setup only, for adults: says when there is no recent complete backup,
 * or when the Recovery Kit that opens backups is missing or was never typed
 * back, with what would be lost and the one thing to do. Shows nothing when
 * both are in order. What Bede does not know it says it does not know.
 */
export default function BackupNotice({ token }: { token: string }) {
  const { t, i18n } = useTranslation()
  const [status, setStatus] = useState<BackupStatus | 'failed' | null>(null)

  useEffect(() => {
    let live = true
    fetchBackupStatus(token).then((s) => { if (live) setStatus(s ?? 'failed') })
    return () => { live = false }
  }, [token])

  if (!status) return null
  const lines: string[] = []
  let next = 'next'
  if (status === 'failed') {
    lines.push(t('backupNotice.failed'))
    next = 'failedNext'
  } else if (!status.applies) {
    return null
  } else if (status.kit === 'none') {
    // No backup can be made without a Kit, so this comes first and alone.
    lines.push(t('backupNotice.noKit'))
    next = 'noKitNext'
  } else if (status.kit === 'unknown') {
    lines.push(t('backupNotice.kitUnread'))
    next = 'kitUnreadNext'
  } else {
    if (status.backup === 'old' && status.last_backup) {
      const date = new Date(status.last_backup).toLocaleDateString(i18n.language, { dateStyle: 'long' })
      lines.push(t('backupNotice.old', { date }))
    } else if (status.backup !== 'recent') {
      lines.push(t('backupNotice.unknown'))
    }
    if (status.kit !== 'confirmed') lines.push(t('backupNotice.unconfirmed'))
  }
  if (!lines.length) return null
  return (
    <section
      data-testid="backup-notice"
      className="rounded-2xl border border-parchment-200 bg-white px-4 py-3 text-sm text-navy-700"
    >
      <h2 className="flex items-center gap-2 font-semibold text-navy-800">
        <ShieldAlert className="h-4 w-4" aria-hidden="true" />
        {t('backupNotice.title')}
      </h2>
      {lines.map((line) => <p key={line} className="mt-1">{line}</p>)}
      <p className="mt-1 text-navy-600">{t(`backupNotice.${next}`)}</p>
    </section>
  )
}
