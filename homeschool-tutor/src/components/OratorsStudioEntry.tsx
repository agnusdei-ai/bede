import { useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Drama, X } from 'lucide-react'

import { fetchOratorStatus } from '../services/oratorsStudioApi'
import { BAR_PANEL_CLASS, NARROW_BUTTON_PADDING_CLASS, ORATOR_LABEL_CLASS } from '../utils/lessonHeaderLayout'
import { MORE_ITEM_CLASS } from './MoreMenu'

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
export default function OratorsStudioEntry({ token, studentName, disabled = false, onOpen, variant = 'bar' }: {
  token: string
  studentName: string
  disabled?: boolean
  onOpen: () => void
  /** 'menu': a row in the lesson bar's More menu, its name written out and
   * its panel opening in place under it. Used where the bar has no room for
   * the button (a phone at large text). The rules and wording are the same. */
  variant?: 'bar' | 'menu'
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

  // The lesson bar renders two copies, one in the bar and one as a More row,
  // and hides one of them by the bar's width (lessonHeaderLayout.ts). A copy
  // hidden while its panel is open would keep the panel open out of sight and
  // show it again when the width changed back, so a copy that stops being
  // rendered closes its panel. A ResizeObserver reports the change to no box.
  const rootRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = rootRef.current
    if (!open || !el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(() => { if (el.getClientRects().length === 0) setOpen(false) })
    ro.observe(el)
    return () => ro.disconnect()
  }, [open])

  const menu = variant === 'menu'
  const testId = menu ? 'orator-entry-menu' : 'orator-entry'
  return (
    <div ref={rootRef} className={menu ? '' : 'relative shrink-0'} data-testid={testId}>
      {menu ? (
        <button
          type="button" aria-expanded={open} aria-controls={panelId} disabled={disabled}
          onClick={() => setOpen((o) => !o)} data-more-item="" className={MORE_ITEM_CLASS}
        >
          <Drama size={16} aria-hidden="true" /> {t('oratorsStudio.title')}
        </button>
      ) : (
        <button
          type="button" aria-expanded={open} aria-controls={panelId} disabled={disabled}
          onClick={() => setOpen((o) => !o)} aria-label={t('oratorsStudio.title')} title={t('oratorsStudio.entryTooltip')}
          className={`inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1.5 whitespace-nowrap rounded-lg border border-navy-300 bg-white px-2.5 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50 disabled:opacity-50 ${NARROW_BUTTON_PADDING_CLASS}`}
        >
          {/* Kept short: the icon alone unless the lesson bar is wide in rem
              (utils/lessonHeaderLayout.ts; measured: at 820 px and 200% text
              the name pushed the button off the row). The title and aria-label
              name it, and TouchTitles shows the title on a tap. */}
          <Drama size={16} aria-hidden="true" />
          <span className={ORATOR_LABEL_CLASS} aria-hidden="true">{t('oratorsStudio.title')}</span>
        </button>
      )}
      {open && (
        <div
          id={panelId} data-testid={`${testId}-panel`} role="region" aria-label={t('oratorsStudio.title')}
          className={menu
            ? 'mx-2 mb-2 rounded-lg border border-sage-200 bg-white p-3'
            : `${BAR_PANEL_CLASS} mt-2 rounded-xl border border-sage-200 bg-parchment-50 p-4 shadow-lg`}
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
