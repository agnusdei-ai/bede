import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { fetchWeeklyReport, type ReportSection, type WeeklyReportData } from '../services/api'

/** One child's last seven days, in the layout the parent chose. Records only:
 * no score, no ranking, and nothing written by the model. */
export default function WeeklyReport({ token, studentName }: { token: string; studentName: string }) {
  const { t } = useTranslation()
  const [report, setReport] = useState<WeeklyReportData | null>(null)

  useEffect(() => {
    let live = true
    setReport(null)
    fetchWeeklyReport(token, studentName)
      .then((r) => { if (live) setReport(r) })
      .catch(() => {})
    return () => { live = false }
  }, [token, studentName])

  if (!report) return null
  const subject = (id: string) => t(`subjects.${id}`)
  const { content } = report

  const body = (section: ReportSection) => {
    switch (section) {
      case 'waiting': {
        const lines = content.waiting ? Object.entries(content.waiting).filter(([, count]) => count > 0) : []
        if (!lines.length) return <p>{t('weekly.nothingWaiting')}</p>
        return <ul>{lines.map(([key, count]) => <li key={key}>{t(`weekly.${key}`, { count })}</li>)}</ul>
      }
      case 'done':
        if (!content.done?.length) return <p>{t('weekly.nothingDone')}</p>
        return (
          <ul className="space-y-1">
            {content.done.map((w) => (
              <li key={w.label}>
                <span className="font-medium">{w.label}</span>
                {': '}
                {(['unaided', 'with_a_hint', 'with_help'] as const)
                  .filter((k) => w[k] > 0)
                  .map((k) => t(`weekly.${k}`, { count: w[k] }))
                  .join(', ')}
              </li>
            ))}
          </ul>
        )
      case 'standout':
        return content.standout?.length ? <p>{content.standout.join(', ')}</p> : null
      case 'held':
        return content.held?.length ? (
          <ul>{content.held.map((h) => <li key={h.subject}>{t('weekly.daysHeld', { subject: subject(h.subject), count: h.days_held })}</li>)}</ul>
        ) : null
      case 'not_reached':
        return content.not_reached?.length ? (
          <ul>
            {content.not_reached.map((n) => (
              <li key={n.subject}>
                {n.days_since === null
                  ? t('weekly.notStarted', { subject: subject(n.subject) })
                  : t('weekly.lastTaught', { subject: subject(n.subject), count: n.days_since })}
              </li>
            ))}
          </ul>
        ) : null
      case 'coming_up':
        return content.coming_up?.length ? (
          <ul>
            {content.coming_up.map((c, i) => (
              <li key={i}>{c.subject ? `${subject(c.subject)}: ${c.note}` : c.note}</li>
            ))}
          </ul>
        ) : null
    }
  }

  return (
    <section className="bg-white rounded-2xl border border-sage-100 shadow-sm p-6" aria-label={t('weekly.title', { name: studentName })}>
      <h2 className="text-sm font-semibold text-gray-700">{t('weekly.title', { name: studentName })}</h2>
      <p className="mb-3 text-xs text-gray-500">{t('weekly.subtitle', { days: report.days })}</p>
      <div className="space-y-3 text-sm text-gray-700">
        {report.sections.map((section) => {
          const inner = body(section)
          if (!inner) return null
          return (
            <div key={section}>
              <h3 className="text-xs font-semibold text-gray-500 mb-0.5">{t(`weekly.section.${section}`)}</h3>
              {inner}
            </div>
          )
        })}
      </div>
      <Link to="/sandbox" className="mt-3 inline-flex min-h-[44px] items-center text-xs font-medium text-navy-600 underline">
        {t('weekly.change')}
      </Link>
    </section>
  )
}
