/**
 * The formation routine's record, for the parent.
 *
 * Bede sells classical formation and rightly never scores it, which left a
 * parent with no record that the routine happened at all. This card says
 * which days Morning Time, Scripture & Bible Study, Saints & Catechism,
 * Latin and Greek were held, and which prayers, poems and words were in
 * Bede's lesson on those days.
 *
 * It is one wrong sentence away from measuring a child's faith, so:
 *
 *  - Days and items only. The server records nothing about the child (no
 *    taking part, no response, no time), so there is nothing here to show,
 *    and the card does not invent it.
 *  - Subjects stay in the server's fixed order, never sorted by how many
 *    days they were held, and there is no total, streak or target.
 *  - One student at a time. Never compared across siblings.
 *  - The caveat is on the card, because the wrong reading is the easy one.
 *
 * Fetches for itself so it can be dropped onto Progress without touching
 * that page's shared load. Renders nothing while loading or on error.
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { BookOpen } from 'lucide-react'

import { fetchFormationRecord, type FormationRecord as FormationRecordData } from '../services/api'

const DAYS = 30

function shortDate(iso: string, language: string): string {
  const d = new Date(`${iso}T12:00:00`)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString(language, { month: 'short', day: 'numeric' })
}

/** One line per item, its dates gathered, most recent first. */
export function groupItems(items: FormationRecordData['items']) {
  const groups = new Map<string, { kind: FormationRecordData['items'][number]['kind']; title: string; dates: string[] }>()
  for (const item of items) {
    const key = `${item.kind}\u0000${item.title}`
    const group = groups.get(key) ?? { kind: item.kind, title: item.title, dates: [] }
    if (!group.dates.includes(item.date)) group.dates.push(item.date)
    groups.set(key, group)
  }
  const out = [...groups.values()]
  for (const g of out) g.dates.sort().reverse()
  out.sort((a, b) => (a.dates[0] < b.dates[0] ? 1 : a.dates[0] > b.dates[0] ? -1 : 0))
  return out
}

export default function FormationRecord({ token, studentName }: { token: string; studentName: string }) {
  const { t, i18n } = useTranslation()
  const [record, setRecord] = useState<FormationRecordData | null>(null)
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    let live = true
    setLoaded(false)
    setRecord(null)
    fetchFormationRecord(token, studentName, DAYS)
      .then((r) => { if (live) setRecord(r) })
      .catch(() => { if (live) setRecord(null) })
      .finally(() => { if (live) setLoaded(true) })
    return () => { live = false }
  }, [token, studentName])

  if (!loaded || !record) return null

  const days = record.since_days
  const groups = groupItems(record.items)
  const empty = record.subjects.length === 0 && groups.length === 0

  return (
    <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-6" data-testid="formation-record">
      <h2 className="mb-1 flex items-center gap-1.5 text-sm font-semibold text-gray-700">
        <BookOpen size={15} className="flex-shrink-0 text-navy-500" />
        {t('formation.title')}
      </h2>
      <p className="mb-3 text-xs text-gray-500">
        {t('formation.subtitle', { name: studentName, days })}
      </p>

      {empty ? (
        <p className="mb-3 text-xs text-gray-500">{t('formation.empty', { name: studentName, days })}</p>
      ) : (
        <>
          {record.subjects.length > 0 && (
            <ul className="mb-3">
              {record.subjects.map((s) => (
                <li key={s.subject} className="border-t border-gray-100 py-2 text-xs text-navy-700 first:border-t-0">
                  {t('formation.heldDays', {
                    subject: t(`subjects.${s.subject}`, { defaultValue: s.label }),
                    count: s.days_held,
                  })}
                </li>
              ))}
            </ul>
          )}
          {groups.length > 0 && (
            <>
              <h3 className="mb-1 text-xs font-semibold text-gray-700">{t('formation.itemsTitle')}</h3>
              <ul className="mb-3">
                {groups.map((g) => (
                  <li key={`${g.kind}-${g.title}`} className="py-1 text-xs text-gray-600">
                    <span className="font-semibold text-navy-700">{t(`formation.kind_${g.kind}`)}</span>
                    {': '}
                    {g.title}
                    <span className="text-gray-500">
                      {' · '}
                      {g.dates.map((d) => shortDate(d, i18n.language)).join(', ')}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}

      <p className="text-xs text-gray-500">{t('formation.caveat')}</p>
    </div>
  )
}
