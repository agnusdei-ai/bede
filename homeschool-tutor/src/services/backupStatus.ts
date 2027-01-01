// What this Bede knows of its own backups (homeschool-api/routers/backup_status.py).
export interface BackupStatus {
  /** false when the records are with an online database provider. */
  applies: boolean
  backup: 'recent' | 'old' | 'unknown'
  last_backup: string | null
  kit: 'confirmed' | 'unconfirmed' | 'none' | 'unknown'
}

/** null when it could not be read: never to be shown as "backed up". */
export async function fetchBackupStatus(token: string): Promise<BackupStatus | null> {
  try {
    const res = await fetch('/api/records-protection', { headers: { Authorization: `Bearer ${token}` } })
    if (!res.ok) return null
    const data = await res.json()
    return typeof data?.applies === 'boolean' ? data : null
  } catch {
    return null
  }
}
