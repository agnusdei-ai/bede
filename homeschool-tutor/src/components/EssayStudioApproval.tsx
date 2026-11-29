import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import {
  decideEssayProposal, getEssaySupport, listEssayProposals, requestEssayProposal, setEssaySupport,
} from '../services/essayStudioApi'
import type {
  EssayParentDraftSummary, EssayProposal, EssayRatingWord, EssaySupportLevel, EssaySupportView,
} from '../services/essayStudioApi'

const LEVELS: EssaySupportLevel[] = ['modeled', 'guided', 'independent']
const RATINGS: EssayRatingWord[] = ['not_yet', 'developing', 'secure']

/** The approver's own time zone, so "one essay a day" follows the household's calendar. */
function householdZone(): string | undefined {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || undefined } catch { return undefined }
}

/**
 * The parent's half of Essay Studio's approval (docs/ESSAY_STUDIO.md,
 * "Approval"). When a student finishes a piece, Bede proposes a reading: the
 * piece in its parts, each beside a phrase of the student's own words, one
 * rating per domain, whether the exercise looks secure, and a support level.
 * Nothing reaches the student's progress record until the parent accepts it,
 * edits it, or rejects it, and a pending reading never approves itself. The
 * student never sees any of this.
 *
 * Also shows where on the ladder the student is working and what support
 * Essay Studio gives, both worked out from approved readings only, with the
 * parent's override, which always wins.
 */
export default function EssayStudioApproval({ token, studentName, drafts, demo = false }: {
  token: string
  studentName: string
  drafts: EssayParentDraftSummary[]
  /** The public demo: the record says nothing is kept rather than pointing
   * at a Progress page the demo does not have. */
  demo?: boolean
}) {
  const { t, i18n } = useTranslation()
  const [proposals, setProposals] = useState<EssayProposal[] | null>(null)
  const [support, setSupport] = useState<EssaySupportView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)

  const refresh = async () => {
    try { setProposals((await listEssayProposals(token, studentName)).proposals ?? []) } catch { setProposals([]) }
    try { setSupport(await getEssaySupport(token, studentName)) } catch { setSupport(null) }
  }

  useEffect(() => {
    let live = true
    setProposals(null); setSupport(null); setError(null)
    listEssayProposals(token, studentName)
      .then((r) => { if (live) setProposals(Array.isArray(r?.proposals) ? r.proposals : []) })
      .catch(() => { if (live) setProposals([]) })
    getEssaySupport(token, studentName)
      .then((r) => { if (live) setSupport(r) })
      .catch(() => { if (live) setSupport(null) })
    return () => { live = false }
  }, [token, studentName])

  if (proposals === null) return null

  const pending = proposals.filter((p) => p.status === 'pending')
  const decided = proposals.filter((p) => p.status !== 'pending')
  const withReading = new Set(proposals.filter((p) => p.status !== 'rejected').map((p) => p.draft_id))
  const unread = drafts.filter((d) => d.status === 'finished' && !withReading.has(d.id))

  const askAgain = async (draftId: string) => {
    setBusy(draftId); setError(null)
    try { await requestEssayProposal(token, studentName, draftId); await refresh() } catch {
      setError(t('essayStudio.approval.requestFailed'))
    } finally { setBusy(null) }
  }

  const override = async (body: { support?: EssaySupportLevel | null; rung?: number | null }) => {
    setError(null)
    try { setSupport(await setEssaySupport(token, studentName, body)) } catch {
      setError(t('essayStudio.approval.overrideFailed'))
    }
  }

  const date = (iso: string) => {
    const d = new Date(iso)
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(i18n.language)
  }

  return (
    <div className="mt-5 min-w-0 space-y-4" data-testid="essay-approval">
      {error && <p role="status" className="text-sm text-red-700">{error}</p>}

      <section aria-labelledby="essay-approval-heading">
        <h3 id="essay-approval-heading" className="text-sm font-semibold text-navy-700">{t('essayStudio.approval.heading')}</h3>
        <p className="mt-1 text-sm text-gray-600">{t('essayStudio.approval.intro')}</p>
        {pending.length === 0 && unread.length === 0 && (
          <p className="mt-2 text-sm text-gray-600">{t('essayStudio.approval.none')}</p>
        )}
        <ul className="mt-2 space-y-3">
          {pending.map((p) => (
            <ProposalCard key={p.id} proposal={p} token={token} studentName={studentName}
              onDone={refresh} onError={() => setError(t('essayStudio.approval.decideFailed'))} />
          ))}
        </ul>
        {unread.length > 0 && (
          <ul className="mt-2 space-y-2">
            {unread.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center gap-2 text-sm text-gray-700">
                <span>{t('essayStudio.approval.noReading', { title: d.title })}</span>
                <button type="button" disabled={busy === d.id} onClick={() => void askAgain(d.id)}
                  className="min-h-[44px] rounded-lg border border-navy-300 px-3 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50 disabled:opacity-60">
                  {t('essayStudio.approval.askAgain')}
                </button>
              </li>
            ))}
          </ul>
        )}
        {decided.length > 0 && (
          <details className="mt-3">
            <summary className="min-h-[44px] cursor-pointer py-2 text-sm font-medium text-navy-700">
              {t('essayStudio.approval.decidedHeading', { count: decided.length })}
            </summary>
            <p className="text-xs text-gray-600">{t(demo ? 'essayStudio.approval.recordIntroDemo' : 'essayStudio.approval.recordIntro')}</p>
            <ul className="mt-2 space-y-3 text-sm text-gray-700" data-testid="essay-decided">
              {decided.map((p) => <DecidedEntry key={p.id} proposal={p} date={date} />)}
            </ul>
          </details>
        )}
      </section>

      {support && (
        <section aria-labelledby="essay-support-heading" className="rounded-lg border border-sage-200 p-3" data-testid="essay-support">
          <h3 id="essay-support-heading" className="text-sm font-semibold text-navy-700">{t('essayStudio.approval.supportHeading')}</h3>
          <p className="mt-1 text-sm text-gray-600">{t('essayStudio.approval.supportIntro')}</p>
          <ol className="mt-2 space-y-1 text-sm">
            {support.ladder.map((r) => (
              <li key={r.index} className={r.index === support.rung ? 'font-semibold text-navy-800' : 'text-gray-700'}>
                <span className="text-gray-500">{t(`essayStudio.approval.band.${r.band}`, { defaultValue: '' })}</span>{' · '}
                {r.label}{r.secure ? ` · ${t('essayStudio.approval.secure')}` : ''}
                {r.index === support.rung ? ` · ${t('essayStudio.approval.workingHere')}` : ''}
              </li>
            ))}
          </ol>
          <p className="mt-2 text-sm text-gray-700">
            {t('essayStudio.approval.supportNow', { level: t(`essayStudio.approval.level.${support.support}`) })}
          </p>
          {support.can_override && (
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="block min-w-0 overflow-hidden text-sm text-gray-700">
                {t('essayStudio.approval.overrideSupport')}
                <select value={support.override?.support ?? ''}
                  onChange={(e) => void override({ ...(support.override ?? {}), support: (e.target.value || null) as EssaySupportLevel | null })}
                  className="mt-1 block min-h-[44px] w-full min-w-0 max-w-full overflow-hidden text-ellipsis rounded-lg border border-sage-300 bg-white px-2 text-sm">
                  <option value="">{t('essayStudio.approval.followWork', { level: t(`essayStudio.approval.level.${support.inferred_support}`) })}</option>
                  {LEVELS.map((l) => <option key={l} value={l}>{t(`essayStudio.approval.level.${l}`)}</option>)}
                </select>
              </label>
              <label className="block min-w-0 overflow-hidden text-sm text-gray-700">
                {t('essayStudio.approval.overrideRung')}
                <select value={support.override?.rung ?? ''}
                  onChange={(e) => void override({ ...(support.override ?? {}), rung: e.target.value === '' ? null : Number(e.target.value) })}
                  className="mt-1 block min-h-[44px] w-full min-w-0 max-w-full overflow-hidden text-ellipsis rounded-lg border border-sage-300 bg-white px-2 text-sm">
                  <option value="">{t('essayStudio.approval.followWork', { level: support.ladder[support.inferred_rung]?.label ?? '' })}</option>
                  {support.ladder.map((r) => <option key={r.index} value={r.index}>{t(`essayStudio.approval.band.${r.band}`, { defaultValue: '' })} · {r.label}</option>)}
                </select>
              </label>
            </div>
          )}
        </section>
      )}
    </div>
  )
}

function ProposalCard({ proposal, token, studentName, onDone, onError }: {
  proposal: EssayProposal
  token: string
  studentName: string
  onDone: () => Promise<void>
  onError: () => void
}) {
  const { t } = useTranslation()
  const p = proposal.proposal
  const [ratings, setRatings] = useState<Record<string, EssayRatingWord>>({ ...p.ratings })
  const [secure, setSecure] = useState(p.secure)
  const [level, setLevel] = useState<EssaySupportLevel>(p.support)
  const [sending, setSending] = useState(false)
  const changed = secure !== p.secure || level !== p.support
    || Object.keys(ratings).some((k) => ratings[k] !== p.ratings[k])

  const send = async (action: 'accept' | 'edit' | 'reject') => {
    setSending(true)
    try {
      const time_zone = householdZone()
      await decideEssayProposal(token, studentName, proposal.id, action === 'edit'
        ? { action, ratings, secure, support: level, time_zone } : { action, time_zone })
      await onDone()
    } catch { onError() } finally { setSending(false) }
  }

  return (
    <li className="min-w-0 rounded-lg border border-amber-200 bg-amber-50/40 p-3 [overflow-wrap:anywhere]" data-testid="essay-proposal">
      <p className="font-medium text-gray-800">{proposal.title || proposal.exercise_label}</p>
      <p className="text-xs text-gray-600">{proposal.exercise_label} · {t('essayStudio.approval.waiting')}</p>
      <div className="mt-2 grid grid-cols-1 gap-3 lg:grid-cols-2">
        <div className="min-w-0">
          <p className="text-xs font-semibold uppercase tracking-wide text-gray-600">{t('essayStudio.approval.theirWords')}</p>
          <div className="mt-1 max-h-72 overflow-y-auto whitespace-pre-wrap rounded-lg bg-white p-3 text-sm text-gray-800" data-testid="essay-proposal-text">
            {proposal.text}
          </div>
        </div>
        <div className="min-w-0">
          <p className="text-xs font-semibold uppercase tracking-wide text-gray-600">{t('essayStudio.approval.parts')}</p>
          <ul className="mt-1 space-y-2">
            {p.parts.map((part, i) => (
              <li key={i} className="text-sm text-gray-800" data-testid="essay-proposal-part">
                <span className="font-semibold">{t(`essayStudio.approval.part.${part.part}`, { defaultValue: part.part })}: </span>
                {part.quote && <q className="italic">{part.quote}</q>} {part.observation}
              </li>
            ))}
          </ul>
        </div>
      </div>
      <fieldset className="mt-3 min-w-0">
        <legend className="text-sm font-semibold text-navy-700">{t('essayStudio.approval.ratingsHeading')}</legend>
        <p className="text-xs text-gray-600">{t('essayStudio.approval.ratingsHint')}</p>
        <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
          {Object.keys(p.ratings).map((d) => (
            <label key={d} className="flex min-w-0 flex-wrap overflow-hidden items-center justify-between gap-2 text-sm text-gray-700">
              <span>{t(`essayStudio.approval.domain.${d}`, { defaultValue: d })}</span>
              <select value={ratings[d]} onChange={(e) => setRatings((r) => ({ ...r, [d]: e.target.value as EssayRatingWord }))}
                className="min-h-[44px] min-w-0 max-w-full overflow-hidden text-ellipsis rounded-lg border border-sage-300 bg-white px-2 text-sm">
                {RATINGS.map((w) => <option key={w} value={w}>{t(`essayStudio.approval.rating.${w}`)}</option>)}
              </select>
            </label>
          ))}
        </div>
        <label className="mt-3 flex min-h-[44px] items-center gap-2 text-sm text-gray-700">
          <input type="checkbox" checked={secure} onChange={(e) => setSecure(e.target.checked)} className="h-5 w-5" />
          {t('essayStudio.approval.secureLabel')}
        </label>
        <label className="mt-1 block min-w-0 overflow-hidden text-sm text-gray-700">
          {t('essayStudio.approval.levelLabel')}
          <select value={level} onChange={(e) => setLevel(e.target.value as EssaySupportLevel)}
            className="mt-1 block min-h-[44px] w-full min-w-0 max-w-full overflow-hidden text-ellipsis rounded-lg border border-sage-300 bg-white px-2 text-sm">
            {LEVELS.map((l) => <option key={l} value={l}>{t(`essayStudio.approval.level.${l}`)}</option>)}
          </select>
        </label>
      </fieldset>
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" disabled={sending} onClick={() => void send(changed ? 'edit' : 'accept')}
          className="min-h-[44px] rounded-lg bg-sage-600 px-4 py-2 text-sm font-medium text-white hover:bg-sage-700 disabled:opacity-60">
          {changed ? t('essayStudio.approval.saveEdits') : t('essayStudio.approval.accept')}
        </button>
        <button type="button" disabled={sending} onClick={() => void send('reject')}
          className="min-h-[44px] rounded-lg border border-gray-300 bg-white px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-60">
          {t('essayStudio.approval.reject')}
        </button>
      </div>
    </li>
  )
}


/** One decided reading, as the record of what the parent approved: the date,
 * the final ratings in words, each change from Bede's proposal, and whether
 * it counted for that day. Words only; no number is ever shown. */
function DecidedEntry({ proposal: p, date }: { proposal: EssayProposal; date: (iso: string) => string }) {
  const { t } = useTranslation()
  const d = p.decision
  const word = (v: unknown) => {
    if (typeof v === 'boolean') return v ? t('essayStudio.approval.yes') : t('essayStudio.approval.no')
    if (v === 'not_yet' || v === 'developing' || v === 'secure') return t(`essayStudio.approval.rating.${v}`)
    if (v === 'modeled' || v === 'guided' || v === 'independent') return t(`essayStudio.approval.level.${v}`)
    return t('essayStudio.approval.notSet')
  }
  const field = (key: string) => key.startsWith('ratings.')
    ? t(`essayStudio.approval.domain.${key.slice(8)}`, { defaultValue: key.slice(8) })
    : key === 'secure' ? t('essayStudio.approval.secureLabel') : t('essayStudio.approval.levelLabel')
  const edits = Object.entries(d?.edits ?? {})
  return (
    <li className="min-w-0 rounded-lg border border-gray-200 p-3 [overflow-wrap:anywhere]" data-testid="essay-decided-entry">
      <p className="font-medium text-navy-800">
        {p.title || p.exercise_label} · {t(`essayStudio.approval.status.${p.status}`)}
        {d?.decided_at ? ` · ${date(d.decided_at)}` : ''}
      </p>
      {d?.final && (
        <ul className="mt-1 space-y-0.5">
          {Object.entries(d.final.ratings).map(([k, v]) => (
            <li key={k}>{t(`essayStudio.approval.domain.${k}`, { defaultValue: k })}: {word(v)}</li>
          ))}
          {d.final.secure && <li>{t('essayStudio.approval.secureLabel')}</li>}
        </ul>
      )}
      {edits.length > 0 && (
        <div className="mt-1">
          <p className="text-xs font-semibold text-gray-600">{t('essayStudio.approval.yourChanges')}</p>
          <ul className="space-y-0.5">
            {edits.map(([k, e]) => (
              <li key={k}>{t('essayStudio.approval.changeLine', { field: field(k), from: word(e.proposed), to: word(e.chosen) })}</li>
            ))}
          </ul>
        </div>
      )}
      {d && p.status !== 'rejected' && (
        <p className="mt-1 text-xs text-gray-600">
          {d.counted ? t('essayStudio.approval.counted') : t('essayStudio.approval.notCounted')}
        </p>
      )}
    </li>
  )
}
