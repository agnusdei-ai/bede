/**
 * A parent's plan for one day: what a child does today, and in what order.
 * Saving never touches the usual plan (routers/pod.py's /pod/today routes).
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { useTranslation } from 'react-i18next'
import { ArrowDown, ArrowUp, Minus, Plus, X } from 'lucide-react'
import {
  clearTodayPlan, CollectionPausedError, fetchBooks, listPodConfigs, ParentalConsentRequiredError, saveTodayPlan, TodayTooLongError,
  type StoredSessionConfig,
} from '../services/api'
import { deriveLocalDate, useSessionStore } from '../store/sessionStore'
import { SUBJECTS, SUBJECT_MAP, type CatalogBook, type Subject, type TodayItem } from '../types'
import { displayNameOf } from '../utils/displayName'
import { effectiveSessionCap } from '../utils/gradeTimer'
import { subjectLabel } from '../utils/subjectLabel'
import {
  dayTotals, guidedDay, newActivityId, startLesson, subjectItems, yearForGrade,
  TODAY_ACTIVITY_MINUTES, TODAY_FOCUS_MAX, TODAY_MAX_ITEMS, TODAY_MAX_MINUTES, TODAY_MIN_MINUTES,
  TODAY_MAX_TOTAL_MINUTES, TODAY_NOTE_MAX, TODAY_TITLE_MAX,
} from '../utils/todayPlan'

const COURSE_SUBJECTS: Subject[] = ['spanish', 'computing', 'movement_health']
const BOOK_SUBJECTS: Subject[] = ['living_books', 'history', 'nature_study', 'saints', 'science']
const RAW = { interpolation: { escapeValue: false } }

const BUTTON = 'min-h-[44px] min-w-[44px] rounded-xl border border-navy-200 px-3 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50 disabled:opacity-40'
const ICON_BUTTON = `${BUTTON} flex items-center justify-center !px-0`
const PRIMARY = 'min-h-[44px] min-w-[44px] rounded-xl bg-navy-500 px-4 py-2 text-sm font-semibold text-white hover:bg-navy-600 disabled:opacity-40'
const FIELD = 'w-full min-h-[44px] rounded-lg border border-gray-300 bg-white px-3 py-2 text-base'

/** What this child's curriculum and grade allow today (as in Setup). */
function allowed(config: StoredSessionConfig, subject: Subject): boolean {
  const usual = config.subjects.includes(subject)
  if (config.grade8_curriculum || config.upper_curriculum) return usual
  if (COURSE_SUBJECTS.includes(subject)) return usual
  return subject !== 'logic' || config.grade_stage !== 'K-2'
}

const withArt = (items: TodayItem[]): TodayItem[] =>
  subjectItems(items).some((i) => i.subject === 'art_music')
    ? items
    : [...items, { kind: 'subject', subject: 'art_music', focus: '', minutes: SUBJECT_MAP.art_music.durationMin }]

/** The usual plan as a day. An older saved plan may lack Art & Music, which
 *  the server adds to every day, so it is shown (and counted) here too. */
const usualItems = (config: StoredSessionConfig): TodayItem[] =>
  withArt(config.subjects.map((subject) => ({
    kind: 'subject', subject, focus: '', minutes: SUBJECT_MAP[subject]?.durationMin ?? TODAY_ACTIVITY_MINUTES,
  })))

/** What a parent has typed for one child and not yet saved, kept while they
 *  look at another child. */
interface Draft {
  items: TodayItem[]
  note: string
  title: string
  minutes: string
  /** Items and note as last loaded or saved. */
  baseline: string
}

const snapshot = (items: TodayItem[], note: string) => JSON.stringify([items, note])
const unsaved = (d: Draft) => !!d.title.trim() || snapshot(d.items, d.note) !== d.baseline

export default function TodayPlan() {
  const { t } = useTranslation()
  const token = useSessionStore((s) => s.token)
  const [searchParams] = useSearchParams()
  const asked = searchParams.get('student')
  const [configs, setConfigs] = useState<StoredSessionConfig[] | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [name, setName] = useState('')
  const drafts = useRef(new Map<string, Draft>())
  const mayLeave = (except?: string) =>
    ![...drafts.current].some(([who, d]) => who !== except && unsaved(d))
    || window.confirm(t('today.leaveConfirm'))

  const load = useCallback(() => {
    if (!token) return
    setLoadFailed(false)
    listPodConfigs(token)
      .then((list) => {
        setConfigs(list)
        setName((list.find((c) => c.student_name === asked) ?? list[0])?.student_name ?? '')
      })
      .catch(() => setLoadFailed(true))
  }, [token, asked])
  useEffect(load, [load])

  const config = configs?.find((c) => c.student_name === name)

  return (
    <div className="min-h-screen bg-parchment-50 p-4 md:p-8">
      <div className="max-w-2xl mx-auto">
        {/* pr-14 keeps clear of the floating text-size button. */}
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4 pr-14">
          <h1 className="text-2xl font-display font-bold text-gray-800">{t('today.title')}</h1>
          <Link to="/setup" className={`${BUTTON} inline-flex items-center`}
            onClick={(e) => { if (!mayLeave()) e.preventDefault() }}>{t('today.back')}</Link>
        </div>

        {loadFailed && (
          <div role="alert" className="space-y-3">
            <p className="text-sm text-red-700">{t('today.loadFailed')}</p>
            <button type="button" className={BUTTON} onClick={load}>{t('today.tryAgain')}</button>
          </div>
        )}
        {configs && configs.length === 0 && <p className="text-sm text-gray-700">{t('today.noPlans')}</p>}
        {configs && configs.length > 1 && (
          <label className="block mb-4 text-sm font-semibold text-gray-700">
            {t('today.child')}
            <select className={`${FIELD} mt-1`} value={name} onChange={(e) => setName(e.target.value)}>
              {configs.map((c) => (
                <option key={c.student_name} value={c.student_name}>{displayNameOf(c)}</option>
              ))}
            </select>
          </label>
        )}
        {config && token && (
          <DayEditor
            key={config.student_name}
            token={token}
            config={config}
            drafts={drafts.current}
            mayLeave={mayLeave}
            onStored={(today) => setConfigs((list) =>
              list?.map((c) => (c.student_name === config.student_name ? { ...c, today } : c)) ?? list)}
          />
        )}
      </div>
    </div>
  )
}

function DayEditor({ token, config, drafts, mayLeave, onStored }: {
  token: string
  config: StoredSessionConfig
  drafts: Map<string, Draft>
  mayLeave: (except?: string) => boolean
  onStored: (today: StoredSessionConfig['today']) => void
}) {
  const { t, i18n } = useTranslation()
  const navigate = useNavigate()
  const date = deriveLocalDate(new Date())
  const spokenDate = new Date().toLocaleDateString(i18n.language, { weekday: 'long', month: 'long', day: 'numeric' })
  const saved = config.today?.date === date ? config.today : null
  const [draft] = useState<Draft>(() => {
    const kept = drafts.get(config.student_name)
    if (kept) return kept
    const items = saved ? saved.items : usualItems(config)
    const note = saved?.child_note ?? ''
    return { items, note, title: '', minutes: String(TODAY_ACTIVITY_MINUTES), baseline: snapshot(items, note) }
  })
  const [items, setItems] = useState(draft.items)
  const [note, setNote] = useState(draft.note)
  const [title, setTitle] = useState(draft.title)
  const [minutes, setMinutes] = useState(draft.minutes)
  const [baseline, setBaseline] = useState(draft.baseline)
  useEffect(() => {
    drafts.set(config.student_name, { items, note, title, minutes, baseline })
  }, [drafts, config.student_name, items, note, title, minutes, baseline])
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<'' | 'saved' | 'cleared'>('')
  const [error, setError] = useState('')
  const childName = displayNameOf(config)

  // Any edit makes the last "Saved" line untrue.
  const change = (next: TodayItem[]) => { setItems(next); setStatus('') }
  const patch = (index: number, item: TodayItem) => change(items.map((it, i) => (i === index ? item : it)))
  const move = (index: number, by: -1 | 1) => {
    const next = [...items]
    const [item] = next.splice(index, 1)
    next.splice(index + by, 0, item)
    change(next)
  }
  // A ready-made day keeps the focus lines of the subjects it has. It asks
  // first if it would lose a focus line, an added subject or an added activity.
  const preset = (kind: 'full' | 'short') => {
    const titles = { practical: t('today.activityPractical'), together: t('today.activityDefault') }
    const next = withArt(guidedDay(kind, titles)
      .filter((i) => i.kind !== 'subject' || allowed(config, i.subject)))
      .map((item) => {
        if (item.kind !== 'subject') return item
        const typed = subjectItems(items).find((i) => i.subject === item.subject)?.focus
        return typed ? { ...item, focus: typed } : item
      })
    const ownTitles = Object.values(titles)
    const kept = subjectItems(next).map((i) => i.subject)
    const loses = items.some((i) => i.kind === 'activity'
      ? !ownTitles.includes(i.title)
      : !kept.includes(i.subject) && (!!i.focus.trim() || !config.subjects.includes(i.subject)))
    if (loses && !window.confirm(t('today.replaceConfirm'))) return
    change(next)
  }

  const inDay = subjectItems(items).map((i) => i.subject)
  const addable = SUBJECTS.map((s) => s.id).filter((id) => !inDay.includes(id) && allowed(config, id))
  const full = items.length >= TODAY_MAX_ITEMS
  const totals = dayTotals(items)
  const tooLong = totals.minutes > TODAY_MAX_TOTAL_MINUTES
  const unadded = !!title.trim()
  const cap = effectiveSessionCap(config.session_cap_minutes)
  const screenLimit = config.screen_time_limit_minutes
  const year = yearForGrade(config.grade)

  const addActivity = (e: React.FormEvent) => {
    e.preventDefault()
    const text = title.trim()
    if (!text || full) return
    const n = Math.round(Number(minutes)) || TODAY_ACTIVITY_MINUTES
    change([...items, {
      kind: 'activity', id: newActivityId(), title: text,
      minutes: Math.min(TODAY_MAX_MINUTES, Math.max(TODAY_MIN_MINUTES, n)),
    }])
    setTitle('')
  }

  const run = async (work: () => Promise<void>) => {
    setBusy(true)
    setError('')
    setStatus('')
    try {
      await work()
    } catch (err) {
      setError(err instanceof TodayTooLongError ? t('today.tooLong')
        : err instanceof ParentalConsentRequiredError ? t('today.consentNeeded')
        : err instanceof CollectionPausedError ? t('today.paused', { name: childName, ...RAW })
          : t('today.saveFailed'))
    } finally {
      setBusy(false)
    }
  }
  const save = () => run(async () => {
    const out = await saveTodayPlan(token, config.student_name, { date, items, child_note: note })
    setItems(out.today.items)
    setNote(out.today.child_note)
    setBaseline(snapshot(out.today.items, out.today.child_note))
    onStored(out.today)
    setStatus('saved')
  })
  const clear = () => {
    const somethingToLose = !!saved || unsaved({ items, note, title, minutes, baseline })
    if (somethingToLose && !window.confirm(t('today.clearConfirm', { name: childName, ...RAW }))) return
    run(async () => {
      await clearTodayPlan(token, config.student_name)
      const usual = usualItems(config)
      setItems(usual)
      setNote('')
      setTitle('')
      setBaseline(snapshot(usual, ''))
      onStored(null)
      setStatus('cleared')
    })
  }
  const startHere = async () => {
    if (!mayLeave(config.student_name)) return
    setBusy(true)
    const { config_version: _version, ...plan } = config
    await startLesson(plan)
    navigate('/session')
  }

  return (
    <div className="space-y-4">
      <div className="text-sm text-gray-700 space-y-1">
        <p className="font-semibold">{t('today.forDate', { date: spokenDate, ...RAW })}</p>
        <p>{t('today.intro', { name: childName, ...RAW })}</p>
      </div>

      <div className="flex flex-wrap gap-2">
        <button type="button" className={BUTTON} onClick={() => preset('full')}>{t('today.fullDay')}</button>
        <button type="button" className={BUTTON} onClick={() => preset('short')}>{t('today.shortDay')}</button>
      </div>

      <ol className="space-y-3">
        {items.map((item, index) => {
          const label = item.kind === 'subject' ? subjectLabel(t, item.subject) : item.title
          const named = { name: label, ...RAW }
          return (
            <li key={item.kind === 'subject' ? item.subject : item.id}
              className="rounded-xl border border-sage-200 bg-white p-3 space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="mr-auto min-w-0 break-words font-semibold text-gray-800">{label}</span>
                <button type="button" className={ICON_BUTTON} aria-label={t('today.moveUp', named)}
                  disabled={index === 0} onClick={() => move(index, -1)}><ArrowUp size={16} aria-hidden="true" /></button>
                <button type="button" className={ICON_BUTTON} aria-label={t('today.moveDown', named)}
                  disabled={index === items.length - 1} onClick={() => move(index, 1)}><ArrowDown size={16} aria-hidden="true" /></button>
                {!(item.kind === 'subject' && item.subject === 'art_music') && (
                  <button type="button" className={ICON_BUTTON} aria-label={t('today.remove', named)}
                    onClick={() => change(items.filter((_, i) => i !== index))}><X size={16} aria-hidden="true" /></button>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button type="button" className={ICON_BUTTON} aria-label={t('today.lessTime', named)}
                  disabled={item.minutes <= TODAY_MIN_MINUTES}
                  onClick={() => patch(index, { ...item, minutes: Math.max(TODAY_MIN_MINUTES, item.minutes - 5) })}>
                  <Minus size={16} aria-hidden="true" />
                </button>
                <span className="text-sm tabular-nums">{t('today.minutes', { count: item.minutes })}</span>
                <button type="button" className={ICON_BUTTON} aria-label={t('today.moreTime', named)}
                  disabled={item.minutes >= TODAY_MAX_MINUTES}
                  onClick={() => patch(index, { ...item, minutes: Math.min(TODAY_MAX_MINUTES, item.minutes + 5) })}>
                  <Plus size={16} aria-hidden="true" />
                </button>
                {item.kind === 'subject' && item.subject !== 'art_music' && !config.subjects.includes(item.subject) && (
                  <span className="text-xs text-gray-600">{t('today.notUsual')}</span>
                )}
              </div>
              {item.kind === 'subject' && item.subject === 'art_music' && (
                <p className="text-xs text-gray-600">{t('today.artStays')}</p>
              )}
              {item.kind === 'subject' && (
                <label className="block text-xs font-medium text-gray-700">
                  {t('today.focusLabel')}
                  <input type="text" className={`${FIELD} mt-1`} maxLength={TODAY_FOCUS_MAX}
                    placeholder={t('today.focusPlaceholder')} value={item.focus}
                    onChange={(e) => patch(index, { ...item, focus: e.target.value })} />
                </label>
              )}
              {item.kind === 'subject' && year !== null && BOOK_SUBJECTS.includes(item.subject) && (
                <BookPicker token={token} year={year} subject={item.subject} name={label}
                  onPick={(book, books) => {
                    // The book goes first; what the parent typed (a page) stays.
                    const value = (b: CatalogBook) => t('today.bookValue', { title: b.title, author: b.author, ...RAW })
                    const earlier = books.map(value).find((v) => item.focus === v || item.focus.startsWith(`${v}, `))
                    const typed = earlier ? item.focus.slice(earlier.length + 2) : item.focus
                    patch(index, {
                      ...item,
                      focus: [value(book), typed].filter(Boolean).join(', ').slice(0, TODAY_FOCUS_MAX),
                    })
                  }} />
              )}
            </li>
          )
        })}
      </ol>

      {addable.length > 0 && (
        <label className="block text-sm font-semibold text-gray-700">
          {t('today.addSubject')}
          <select className={`${FIELD} mt-1`} value="" disabled={full}
            onChange={(e) => {
              const subject = e.target.value as Subject
              if (subject) change([...items, { kind: 'subject', subject, focus: '', minutes: SUBJECT_MAP[subject].durationMin }])
            }}>
            <option value="">{t('today.addSubject')}</option>
            {addable.map((id) => (
              <option key={id} value={id}>
                {subjectLabel(t, id)}{config.subjects.includes(id) ? '' : ` (${t('today.notUsual')})`}
              </option>
            ))}
          </select>
        </label>
      )}

      <form onSubmit={addActivity} className="rounded-xl border border-sage-200 bg-white p-3 space-y-2">
        <p className="text-sm font-semibold text-gray-700">{t('today.addActivity')}</p>
        <label className="block text-xs font-medium text-gray-700">
          {t('today.activityName')}
          <input type="text" className={`${FIELD} mt-1`} maxLength={TODAY_TITLE_MAX}
            placeholder={t('today.activityPlaceholder')} value={title}
            onChange={(e) => { setTitle(e.target.value); setStatus('') }} />
        </label>
        <div className="flex flex-wrap items-end gap-2">
          <label className="block text-xs font-medium text-gray-700">
            {t('today.minutesLabel')}
            <input type="number" inputMode="numeric" className={`${FIELD} mt-1 !w-24`} min={TODAY_MIN_MINUTES}
              max={TODAY_MAX_MINUTES} value={minutes} onChange={(e) => setMinutes(e.target.value)} />
          </label>
          <button type="submit" className={BUTTON} disabled={!unadded || full}>{t('today.addActivityButton')}</button>
        </div>
      </form>

      <label className="block text-sm font-semibold text-gray-700">
        {t('today.noteLabel')}
        <textarea className={`${FIELD} mt-1`} rows={3} maxLength={TODAY_NOTE_MAX}
          placeholder={t('today.notePlaceholder')} value={note}
          onChange={(e) => { setNote(e.target.value); setStatus('') }} />
      </label>
      <p className="text-xs text-gray-600">{t('today.privacy')}</p>
      <p className="text-xs text-gray-600">{t('today.setupNote')}</p>

      <p className="text-sm font-semibold text-gray-800">
        {t('today.total', { minutes: totals.minutes, withBreaks: totals.withBreaks })}
      </p>
      {tooLong && <p className="text-sm text-red-700">{t('today.tooLong')}</p>}
      {totals.withBreaks > cap && <p className="text-sm text-amber-800">{t('today.capWarning', { minutes: cap })}</p>}
      {!!screenLimit && screenLimit < totals.minutes && (
        <p className="text-sm text-amber-800">{t('today.eyeRest', { minutes: screenLimit })}</p>
      )}

      {unadded && <p className="text-sm text-amber-800">{t('today.unadded')}</p>}

      <div className="flex flex-wrap gap-2">
        <button type="button" className={PRIMARY} disabled={busy || tooLong || unadded} onClick={save}>
          {t(busy ? 'today.saving' : 'today.save')}
        </button>
        <button type="button" className={BUTTON} disabled={busy} onClick={clear}>{t('today.clear')}</button>
      </div>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      <p role="status" className="text-sm text-green-800">
        {status === 'saved' && t('today.saved', { date: spokenDate, name: childName, ...RAW })}
        {status === 'cleared' && t('today.cleared')}
      </p>
      {status === 'saved' && (
        <button type="button" className={PRIMARY} disabled={busy} onClick={startHere}>{t('today.startHere')}</button>
      )}
    </div>
  )
}

function BookPicker({ token, year, subject, name, onPick }: {
  token: string
  year: number
  subject: Subject
  name: string
  onPick: (book: CatalogBook, books: CatalogBook[]) => void
}) {
  const { t } = useTranslation()
  const [books, setBooks] = useState<CatalogBook[]>([])
  useEffect(() => {
    let live = true
    // No list, no picker: the parent can still type the focus.
    fetchBooks(token, year, subject).then((list) => { if (live) setBooks(list) }).catch(() => {})
    return () => { live = false }
  }, [token, year, subject])
  if (books.length === 0) return null
  return (
    <select className={FIELD} value="" aria-label={`${t('today.pickBook')}: ${name}`}
      onChange={(e) => {
        const book = books.find((b) => b.id === e.target.value)
        if (book) onPick(book, books)
      }}>
      <option value="">{t('today.pickBook')}</option>
      {books.map((b) => <option key={b.id} value={b.id}>{t('today.bookValue', { title: b.title, author: b.author, ...RAW })}</option>)}
    </select>
  )
}
