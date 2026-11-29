import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PenLine } from 'lucide-react'

import {
  archiveEssayDraft, deleteEssayDraft, getEssayDraft, listEssayDrafts, restoreEssayDraft,
} from '../services/essayStudioApi'
import type { EssayDraft, EssayParentDraftSummary } from '../services/essayStudioApi'
import { CoachingView, partOf } from './EssayStudio'
import EssayStudioApproval from './EssayStudioApproval'

/**
 * The parent's view of a learner's Essay Studio drafts on Progress
 * (docs/ESSAY_STUDIO.md, "Who can do what"): every draft, finished ones
 * included, with how much was pasted in, and a read-only view of the writing
 * and the latest coaching. Archive is the usual way to put an essay away;
 * archived essays sit in their own list, where they can be restored or, as a
 * separate confirmed step, deleted. Bede's proposed readings and the support
 * settings are in EssayStudioApproval. Renders nothing when the list cannot be
 * read (not this learner's grade, an older server) or is empty.
 */
export default function EssayStudioParentCard({ token, studentName }: { token: string; studentName: string }) {
  const { t, i18n } = useTranslation()
  const [drafts, setDrafts] = useState<EssayParentDraftSummary[] | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [detail, setDetail] = useState<Record<string, EssayDraft>>({})
  const [confirming, setConfirming] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    setDrafts(null); setOpen(null); setDetail({}); setConfirming(null); setError(null)
    listEssayDrafts(token, studentName)
      .then((r) => { if (live) setDrafts(Array.isArray(r?.drafts) ? r.drafts : []) })
      .catch(() => { if (live) setDrafts([]) })
    return () => { live = false }
  }, [token, studentName])

  if (!drafts || drafts.length === 0) return null

  const toggle = async (id: string) => {
    if (open === id) { setOpen(null); return }
    setOpen(id)
    if (!detail[id]) {
      try {
        const d = await getEssayDraft(token, studentName, id)
        setDetail((m) => ({ ...m, [id]: d }))
      } catch { setError(t('essayStudio.loadError')) }
    }
  }

  const archive = async (id: string, restore = false) => {
    setError(null)
    try {
      const out = await (restore ? restoreEssayDraft : archiveEssayDraft)(token, studentName, id)
      setDrafts((ds) => (ds ?? []).map((d) => (d.id === id ? { ...d, status: out.status } : d)))
      setConfirming(null)
      if (open === id) setOpen(null)
    } catch {
      setError(t('essayStudio.archiveFailed'))
    }
  }

  const remove = async (id: string) => {
    setError(null)
    try {
      await deleteEssayDraft(token, studentName, id)
      setDrafts((ds) => (ds ?? []).filter((d) => d.id !== id))
      setConfirming(null)
      if (open === id) setOpen(null)
    } catch {
      setError(t('essayStudio.deleteFailed'))
    }
  }

  const rows = (list: EssayParentDraftSummary[], archived: boolean) => (
      <ul className="space-y-3">
          {list.map((s) => {
            const d = detail[s.id]
            return (
              <li key={s.id} className="rounded-lg border border-sage-200 p-3" data-testid="essay-parent-row">
                <p className="font-medium text-gray-800">{s.title}</p>
                <p className="text-xs text-gray-600">
                  {s.status === 'finished' ? t('essayStudio.statusFinished')
                    : s.status === 'archived' ? t('essayStudio.statusArchived')
                      : s.status === 'set_aside' ? t('essayStudio.statusSetAside')
                        : `${t('essayStudio.statusActive')} · ${t(`essayStudio.part.${partOf(s.stage)}`)}`}
                  {' · '}{t('essayStudio.wordCount', { count: s.word_count })}
                  {' · '}{t('essayStudio.parentUpdated', { date: date(s.updated_at) })}
                </p>
                <p className="text-xs text-gray-600">{t('essayStudio.pasted', { count: s.pasted_chars ?? 0 })}</p>
                <div className="mt-2 flex flex-wrap gap-2">
                  <button
                    type="button" aria-expanded={open === s.id} onClick={() => void toggle(s.id)}
                    className="min-h-[44px] rounded-lg border border-sage-300 px-3 py-2 text-sm font-medium text-navy-700 hover:bg-sage-50"
                  >
                    {open === s.id ? t('essayStudio.hide') : t('essayStudio.show')}
                  </button>
                  {!archived && (
                    <button
                      type="button" onClick={() => void archive(s.id)}
                      className="min-h-[44px] rounded-lg border border-sage-300 px-3 py-2 text-sm font-medium text-navy-700 hover:bg-sage-50"
                    >
                      {t('essayStudio.archive')}
                    </button>
                  )}
                  {archived && (
                    <button
                      type="button" onClick={() => void archive(s.id, true)}
                      className="min-h-[44px] rounded-lg border border-sage-300 px-3 py-2 text-sm font-medium text-navy-700 hover:bg-sage-50"
                    >
                      {t('essayStudio.restore')}
                    </button>
                  )}
                  {archived && confirming !== s.id && (
                    <button
                      type="button" onClick={() => setConfirming(s.id)}
                      className="min-h-[44px] rounded-lg px-3 py-2 text-sm font-medium text-red-700 hover:bg-red-50"
                    >
                      {t('essayStudio.delete')}
                    </button>
                  )}
                </div>
                {confirming === s.id && (
                  <div role="alertdialog" aria-label={t('essayStudio.deleteConfirm')} className="mt-2 rounded-lg border border-red-200 bg-red-50 p-3">
                    <p className="text-sm text-gray-800">{t('essayStudio.deleteConfirm')}</p>
                    <div className="mt-2 flex flex-wrap gap-2">
                      <button type="button" onClick={() => void remove(s.id)} className="min-h-[44px] rounded-lg bg-red-700 px-3 py-2 text-sm font-medium text-white hover:bg-red-800">
                        {t('essayStudio.deleteYes')}
                      </button>
                      <button type="button" onClick={() => setConfirming(null)} className="min-h-[44px] rounded-lg border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700">
                        {t('essayStudio.deleteNo')}
                      </button>
                    </div>
                  </div>
                )}
                {open === s.id && d && (
                  <div className="mt-3 space-y-2 text-sm leading-[var(--bede-line-height,1.625)] text-gray-800" data-testid="essay-parent-detail">
                    {d.prompt && <p><span className="font-semibold">{t('essayStudio.taskHeading')}: </span>{d.prompt}</p>}
                    {(d.model_source || d.model_observation) && (
                      <p><span className="font-semibold">{t('essayStudio.modelHeading')}: </span>{[d.model_source, d.model_observation].filter(Boolean).join(' — ')}</p>
                    )}
                    {d.position && <p><span className="font-semibold">{t('essayStudio.positionHeading')}: </span>{d.position}</p>}
                    {d.opposing_view && <p><span className="font-semibold">{t('essayStudio.opposingHeading')}: </span>{d.opposing_view}</p>}
                    {d.plan?.length > 0 && (
                      <div><p className="font-semibold">{t('essayStudio.planHeading')}</p>
                        <ol className="list-decimal pl-5">{d.plan.map((p, i) => <li key={i}>{p}</li>)}</ol></div>
                    )}
                    <div className="whitespace-pre-wrap rounded-lg bg-parchment-50 p-3">{d.text || t('essayStudio.parentNoText')}</div>
                    {d.reflection && <p><span className="font-semibold">{t('essayStudio.reflectHeading')}: </span>{d.reflection}</p>}
                    <p className="font-semibold">{t('essayStudio.latestCoaching')}</p>
                    {d.coaching
                      ? <><p className="text-xs text-gray-600">{t('essayStudio.formative')}</p><CoachingView coaching={d.coaching} /></>
                      : <p className="text-gray-600">{t('essayStudio.noCoaching')}</p>}
                  </div>
                )}
              </li>
            )
          })}
        </ul>
    )

  const current = drafts.filter((d) => d.status !== 'archived')
  const archivedList = drafts.filter((d) => d.status === 'archived')

  const date = (iso: string) => {
    const d = new Date(iso)
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(i18n.language)
  }

  return (
    <section className="bg-white rounded-2xl border border-sage-100 shadow-sm p-5" data-testid="essay-parent-card">
      <h2 className="flex items-center gap-2 text-base font-semibold text-navy-700">
        <PenLine size={16} /> {t('essayStudio.title')}
      </h2>
      <p className="mt-1 mb-3 text-sm text-gray-600">{t('essayStudio.parentIntro', { name: studentName })}</p>
      {error && <p role="status" className="mb-2 text-sm text-red-700">{error}</p>}
      {rows(current, false)}
      {archivedList.length > 0 && (
        <details className="mt-4" data-testid="essay-archived">
          <summary className="min-h-[44px] cursor-pointer py-2 text-sm font-semibold text-navy-700">
            {t('essayStudio.archivedHeading', { count: archivedList.length })}
          </summary>
          {rows(archivedList, true)}
        </details>
      )}
      <EssayStudioApproval token={token} studentName={studentName} drafts={drafts} />
    </section>
  )
}
