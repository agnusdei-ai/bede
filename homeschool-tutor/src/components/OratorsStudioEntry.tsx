import { useEffect, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Drama, X } from 'lucide-react'

import { fetchOratorStatus } from '../services/oratorsStudioApi'

type Closed = 'grade' | 'subject' | 'unavailable'

/**
 * Orator's Studio's button in the lesson's top bar, on every subject, beside
 * Essay Studio's. Bede's invitation card (Art & Music, Language Arts) opens
 * the same studio.
 *
 * Tapping it opens a small panel. Where the studio is open to this child it
 * offers to open it; where it is not, it says why in one plain sentence: it
 * opens in grade 3, or the plan has neither Art & Music nor Language Arts.
 * The server decides every rule.
 */
export default function OratorsStudioEntry({ token, studentName, disabled = false, onOpen }: {
  token: string
  studentName: string
  disabled?: boolean
  onOpen: () => void
}) {
  const { t } = useTranslation()
  const panelId = useId()
  const [open, setOpen] = useState(false)
  const [closed, setClosed] = useState<Closed | null>(null)
  const [ready, setReady] = useState(false)

  useEffect(() => {
    if (!open) return
    let live = true
    setReady(false)
    setClosed(null)
    fetchOratorStatus(token, studentName)
      .then((s) => {
        if (!live) return
        setClosed(s.available ? null : s.reason === 'grade' ? 'grade' : s.reason === 'subject' ? 'subject' : 'unavailable')
        setReady(true)
      })
      .catch(() => { if (live) { setClosed('unavailable'); setReady(true) } })
    return () => { live = false }
  }, [open, token, studentName])

  return (
    <div className="relative shrink-0" data-testid="orator-entry">
      <button
        type="button" aria-expanded={open} aria-controls={panelId} disabled={disabled}
        onClick={() => setOpen((o) => !o)} aria-label={t('oratorsStudio.title')} title={t('oratorsStudio.title')}
        className="inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1.5 whitespace-nowrap rounded-lg border border-navy-300 bg-white px-2.5 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50 disabled:opacity-50"
      >
        {/* One header row, kept short: the icon alone below a wide screen,
            the name from 1024 px (measured: at 820 px and 200% text the name
            pushed the button off the row). The title and aria-label name it,
            and TouchTitles shows the title on a tap. */}
        <Drama size={16} aria-hidden="true" />
        <span className="hidden lg:inline" aria-hidden="true">{t('oratorsStudio.title')}</span>
      </button>
      {open && (
        <div
          id={panelId} data-testid="orator-entry-panel" role="region" aria-label={t('oratorsStudio.title')}
          className="fixed inset-x-2 z-40 mt-2 rounded-xl border border-sage-200 bg-parchment-50 p-4 shadow-lg lg:absolute lg:inset-x-auto lg:right-0 lg:top-full lg:w-96"
        >
          <div className="flex items-start justify-between gap-2">
            <p className="text-sm text-gray-700">{t('oratorsStudio.promise')}</p>
            <button
              type="button" onClick={() => setOpen(false)} aria-label={t('oratorsStudio.entryClose')}
              className="-m-2 min-h-[44px] min-w-[44px] shrink-0 rounded-lg p-2 text-gray-500 hover:text-gray-700"
            >
              <X size={16} aria-hidden="true" />
            </button>
          </div>
          {!ready ? null : closed === null ? (
            <button
              type="button" disabled={disabled} onClick={() => { setOpen(false); onOpen() }}
              className="mt-3 min-h-[44px] rounded-lg bg-navy-600 px-4 py-2 text-sm font-semibold text-white hover:bg-navy-700 disabled:opacity-50"
            >
              {t('oratorsStudio.open')}
            </button>
          ) : (
            <p className="mt-2 text-sm text-gray-700" data-testid="orator-entry-closed">
              {t(closed === 'grade' ? 'oratorsStudio.entryOpensInGrade3'
                : closed === 'subject' ? 'oratorsStudio.entryNeedsSubject'
                : 'oratorsStudio.entryUnavailable')}
            </p>
          )}
        </div>
      )}
    </div>
  )
}
