/**
 * Recitation observations on Progress, for grown-ups (docs/DECISIONS.md entry
 * 56, phase 1). One view, two areas kept apart: Orator's Studio and
 * Shakespeare practice. Each is a proposal; nothing counts in phase 1.
 * While the trace is not collecting it shows earlier observations with a
 * note, and renders nothing when there are none.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { fetchRecitationObservations, type RecitationObservation } from '../services/api'
import ObservationItem from './ObservationItem'

const AREAS = ['orators_studio', 'shakespeare_recitation'] as const

export default function RecitationObservations({ token, studentName }: { token: string; studentName: string }) {
  const { t } = useTranslation()
  const [items, setItems] = useState<RecitationObservation[] | null>(null)
  const [collecting, setCollecting] = useState(false)
  useEffect(() => {
    let live = true
    setItems(null)
    fetchRecitationObservations(token, studentName)
      .then((r) => {
        if (!live) return
        setCollecting(r.collecting)
        setItems(r.collecting || r.observations.length > 0 ? r.observations : null)
      })
      .catch(() => { if (live) setItems(null) })
    return () => { live = false }
  }, [token, studentName])
  if (items === null) return null
  return (
    <section className="rounded-2xl border border-navy-100 bg-white p-5" aria-labelledby="recitation-observations-title">
      <h2 id="recitation-observations-title" className="text-lg font-display font-bold text-navy-800">{t('masteryTrace.observationsTitle')}</h2>
      <p className="mt-1 text-sm text-gray-600">{t('masteryTrace.observationsSubtitle')}</p>
      <p className="mt-1 text-sm text-gray-600">{t('masteryTrace.passageComparisonNote')}</p>
      {!collecting && <p className="mt-1 text-sm text-amber-800">{t('masteryTrace.notCollecting')}</p>}
      {AREAS.map((area) => {
        const mine = items.filter((o) => o.area === area)
        return (
          <div key={area} className="mt-4" data-area={area}>
            <h3 className="text-sm font-semibold text-navy-800">
              {area === 'orators_studio' ? t('masteryTrace.areaOrators') : t('masteryTrace.areaShakespeare')}
            </h3>
            {mine.length === 0
              ? <p className="mt-1 text-sm text-gray-600">{t('masteryTrace.noObservations')}</p>
              : <ul className="mt-2 space-y-2">{mine.map((o, i) => <ObservationItem key={o.id ?? i} o={o} />)}</ul>}
          </div>
        )
      })}
    </section>
  )
}
