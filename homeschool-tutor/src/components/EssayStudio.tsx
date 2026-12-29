import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import type { ChangeEvent, ClipboardEvent, ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronLeft, ChevronRight, Loader2, Plus, X } from 'lucide-react'

import { ParentalConsentRequiredError } from '../services/api'
import {
  ESSAY_MAX_CHARS, ESSAY_MAX_PLAN_POINTS, EssayStudioError, completeEssayDraft, getEssayDraft,
  requestEssayCoaching, saveEssayDraft, stepEssaySupport,
} from '../services/essayStudioApi'
import { trackSaves } from '../services/openSessions'
import type { EssayCoaching, EssayDraft, EssayFields, EssayStage } from '../services/essayStudioApi'
import { EssayArt } from './StudioArt'

/** How long after the last keystroke the draft saves itself. */
export const AUTOSAVE_DELAY_MS = 1500
/** How long a failed save waits before it tries again. */
export const SAVE_RETRY_MS = 5000
/** The most a short plan or model line may hold. The contract states no
 *  limit for these fields; this keeps a pasted page out of a one-line box. */
export const SHORT_FIELD_MAX_CHARS = 400
/** The most a position, opposing view, observation or reflection may hold:
 *  the server's own limit, so a long answer never makes every save fail. */
export const LONG_FIELD_MAX_CHARS = 1200

/** How many lines of the reader's own text fit on screen before the studio
 *  lets the whole page scroll instead of pinning its header and footer.
 *  Measured in root-font units, so a larger text size on the same screen
 *  counts as a smaller screen: at 200% on a phone the pinned frame left a
 *  thin strip for the writing. */
export const CRAMPED_HEIGHT_REM = 40

/** True when the screen holds fewer than CRAMPED_HEIGHT_REM lines of the
 *  current root text size. Follows resizes and text-size changes. */
export function useCrampedScreen(): boolean {
  const measure = () => {
    try {
      const root = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16
      return window.innerHeight / root < CRAMPED_HEIGHT_REM
    } catch { return false }
  }
  const [cramped, setCramped] = useState(measure)
  useEffect(() => {
    const update = () => setCramped(measure())
    window.addEventListener('resize', update)
    const watcher = new MutationObserver(update)
    watcher.observe(document.documentElement, { attributes: true, attributeFilter: ['style'] })
    return () => { window.removeEventListener('resize', update); watcher.disconnect() }
  }, [])
  return cramped
}

/** The device's safety copy of writing the server has not acknowledged yet.
 *  One per learner and draft, in this tab only; cleared on a saved reply. */
export function safetyCopyKey(studentName: string, draftId: string): string {
  return `bede-essay-unsaved:${studentName}:${draftId}`
}

interface SafetyCopy { version: number; stage: EssayStage; fields: EssayFields }

function readSafetyCopy(key: string): SafetyCopy | null {
  try {
    const raw = sessionStorage.getItem(key)
    if (!raw) return null
    const v = JSON.parse(raw)
    if (!v || typeof v.version !== 'number' || !v.fields || typeof v.fields.text !== 'string') return null
    return v as SafetyCopy
  } catch { return null }
}
function writeSafetyCopy(key: string, copy: SafetyCopy) {
  try { sessionStorage.setItem(key, JSON.stringify(copy)) } catch { /* storage unavailable */ }
}
function clearSafetyCopy(key: string) {
  try { sessionStorage.removeItem(key) } catch { /* storage unavailable */ }
}

const EMPTY_FIELDS: EssayFields = {
  model_source: '', model_observation: '', position: '', opposing_view: '', plan: [], text: '', reflection: '',
}

function fieldsOf(d: EssayDraft): EssayFields {
  return {
    model_source: d.model_source ?? '', model_observation: d.model_observation ?? '',
    position: d.position ?? '', opposing_view: d.opposing_view ?? '',
    plan: [...(d.plan ?? [])], text: d.text ?? '', reflection: d.reflection ?? '',
  }
}

function sameFields(a: EssayFields, b: EssayFields): boolean {
  return a.model_source === b.model_source && a.model_observation === b.model_observation
    && a.position === b.position && a.opposing_view === b.opposing_view && a.text === b.text
    && a.reflection === b.reflection
    && a.plan.filter((p) => p.trim()).join('\n') === b.plan.filter((p) => p.trim()).join('\n')
}

/** The finished view opens wherever the last step was scrolled to; bring the
 *  message into sight. */
const showFinishedMessage = (el: HTMLElement | null) => { el?.scrollIntoView?.({ block: 'center' }) }

function countWords(text: string): number {
  const s = text.trim()
  return s ? s.split(/\s+/).length : 0
}

type SaveState = 'idle' | 'saving' | 'saved' | 'error'
type View = 'draft' | 'coaching'
/** Three plain steps. Each covers several stored stages, so the server's
 *  stage list (docs/ESSAY_STUDIO.md) stays as it is. */
export type Part = 'ready' | 'write' | 'check'
const PARTS: Part[] = ['ready', 'write', 'check']
export function partOf(stage: EssayStage): Part {
  if (stage === 'draft' || stage === 'examine' || stage === 'revise') return 'write'
  if (stage === 'reflect') return 'check'
  return 'ready'
}

/**
 * Essay Studio: a full-screen sheet over the chat where a grade 6-12 student
 * works through one essay (docs/ESSAY_STUDIO.md): task, model, position, the
 * other side (refutation and thesis), plan, draft, examine, revise, reflect.
 *
 * One workspace, not tabs. The draft is central; the earlier steps are compact
 * sections above it, and the step line highlights where the student is. Any
 * step can be visited at any time, and the draft resumes at its saved step.
 *
 * Bede's coaching sits beside the draft on a large screen and behind a
 * Draft / Coaching switch below `lg`. Both panels stay mounted (hidden with
 * CSS), and the editor's selection and scroll are put back on return. The
 * coaching is shown, never inserted: no control here copies Bede's words into
 * any field, and the model is a separate, labelled panel that holds only the
 * student's notes about their own book.
 *
 * Saving: AUTOSAVE_DELAY_MS after typing stops, carrying the version it was
 * based on and the typed/pasted character counts since the last save. "Saved"
 * shows only after the server answers with a 2xx. Until then the writing is
 * kept in component state and in a sessionStorage safety copy, and a failed
 * save retries. A 409 loads the server's copy, says so, and shows the
 * student's unsaved writing in a separate box to copy from.
 */
export default function EssayStudio({
  token, studentName, draftId, onClose,
}: {
  token: string
  studentName: string
  draftId: string
  onClose: () => void
}) {
  const { t } = useTranslation()
  const ids = useId()
  const cramped = useCrampedScreen()
  const draftPanelId = `${ids}-draft`
  const coachingPanelId = `${ids}-coaching`
  const copyKey = safetyCopyKey(studentName, draftId)

  const [draft, setDraft] = useState<EssayDraft | null>(null)
  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [fields, setFields] = useState<EssayFields>(EMPTY_FIELDS)
  const [stage, setStage] = useState<EssayStage>('task')
  const [saveState, setSaveState] = useState<SaveState>('idle')
  const [notice, setNotice] = useState<string | null>(null)
  const [conflictCopy, setConflictCopy] = useState<string | null>(null)
  const [safeguardingMessage, setSafeguardingMessage] = useState<string | null>(null)
  // The last supportive reply coaching gave; the finished view keeps it.
  const supportiveRef = useRef<string | null>(null)
  const [view, setView] = useState<View>('draft')
  const [unreadCoaching, setUnreadCoaching] = useState(false)
  const [announcement, setAnnouncement] = useState('')
  const [coachBusy, setCoachBusy] = useState(false)
  const [completeBusy, setCompleteBusy] = useState(false)

  // Everything a save reads lives in refs, so a save started by a timer sends
  // what is on screen now, not what was there when it was armed.
  const latest = useRef({ fields, stage })
  const versionRef = useRef(0)
  const dirtyRef = useRef(false)
  // Grades 3-5: the student marked the model read; travels with the next save.
  const modelReadRef = useRef(false)
  const typedRef = useRef(0)
  const pastedRef = useRef(0)
  const pasteLenRef = useRef(0)
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const inFlightRef = useRef<Promise<boolean> | null>(null)
  const mountedRef = useRef(true)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const editorMemory = useRef<{ start: number; end: number; scroll: number; page: number } | null>(null)

  const clearTimer = () => {
    if (timerRef.current) clearTimeout(timerRef.current)
    timerRef.current = null
  }

  const labelledCopy = useCallback((f: EssayFields): string => {
    const parts: [string, string][] = [
      [t('essayStudio.modelSource'), f.model_source],
      [t('essayStudio.modelObservation'), f.model_observation],
      [t('essayStudio.positionHeading'), f.position],
      [t('essayStudio.opposingHeading'), f.opposing_view],
      [t('essayStudio.planHeading'), f.plan.filter((p) => p.trim()).join('\n')],
      [t('essayStudio.draftLabel'), f.text],
      [t('essayStudio.reflectHeading'), f.reflection],
    ]
    return parts.filter(([, v]) => v.trim()).map(([k, v]) => `${k}:\n${v}`).join('\n\n')
  }, [t])

  const applyDraft = useCallback((d: EssayDraft) => {
    const f = fieldsOf(d)
    setDraft(d)
    setFields(f)
    setStage(d.stage)
    latest.current = { fields: f, stage: d.stage }
    versionRef.current = d.version
    modelReadRef.current = !!d.model_read
    dirtyRef.current = false
    typedRef.current = 0
    pastedRef.current = 0
  }, [])

  const scheduleSave = () => {
    clearTimer()
    timerRef.current = setTimeout(() => { void saveRef.current() }, AUTOSAVE_DELAY_MS)
  }

  const markChanged = () => {
    dirtyRef.current = true
    writeSafetyCopy(copyKey, { version: versionRef.current, stage: latest.current.stage, fields: latest.current.fields })
    scheduleSave()
  }

  const load = useCallback(async () => {
    setLoadState('loading')
    try {
      const d = await getEssayDraft(token, studentName, draftId)
      if (!mountedRef.current) return
      applyDraft(d)
      setLoadState('ready')
      // Writing this device kept but the server never acknowledged.
      const copy = readSafetyCopy(copyKey)
      if (copy && !sameFields(copy.fields, fieldsOf(d))) {
        if (copy.version === d.version && d.status === 'active') {
          setFields(copy.fields)
          setStage(copy.stage)
          latest.current = { fields: copy.fields, stage: copy.stage }
          setNotice(t('essayStudio.restoredLocal'))
          dirtyRef.current = true
          scheduleSave()
        } else {
          setConflictCopy(labelledCopy(copy.fields))
        }
      } else if (copy) {
        clearSafetyCopy(copyKey)
      }
    } catch {
      if (mountedRef.current) setLoadState('error')
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, studentName, draftId, applyDraft, copyKey, labelledCopy, t])

  /** Another device saved a newer copy: load it, say so plainly, and keep
   *  the student's unsaved writing visible to copy from. Neither copy is
   *  written over the other. */
  const reloadAfterConflict = useCallback(async () => {
    clearTimer()
    const unsaved = latest.current.fields
    try {
      const d = await getEssayDraft(token, studentName, draftId)
      if (!mountedRef.current) return
      applyDraft(d)
      setSaveState('saved')
      if (!sameFields(unsaved, fieldsOf(d))) setConflictCopy(labelledCopy(unsaved))
    } catch {
      if (mountedRef.current) {
        setConflictCopy(labelledCopy(unsaved))
        setSaveState('error')
      }
    }
    if (mountedRef.current) setNotice(t('essayStudio.conflict'))
  }, [token, studentName, draftId, applyDraft, labelledCopy, t])

  const save = useCallback(async (): Promise<boolean> => {
    if (inFlightRef.current) {
      const ok = await inFlightRef.current
      if (!ok) return false
    }
    if (!dirtyRef.current) return true
    clearTimer()
    const { fields: f, stage: s } = latest.current
    const sentTyped = typedRef.current
    const sentPasted = pastedRef.current
    dirtyRef.current = false
    if (mountedRef.current) setSaveState('saving')
    const attempt = (async () => {
      try {
        const res = await saveEssayDraft(token, studentName, draftId, {
          version: versionRef.current,
          stage: s,
          model_source: f.model_source,
          model_observation: f.model_observation,
          position: f.position,
          opposing_view: f.opposing_view,
          plan: f.plan.filter((x) => x.trim()),
          text: f.text,
          reflection: f.reflection,
          ...(modelReadRef.current ? { model_read: true } : {}),
          typed_chars: sentTyped,
          pasted_chars: sentPasted,
        })
        versionRef.current = res.version
        typedRef.current -= sentTyped
        pastedRef.current -= sentPasted
        if (!dirtyRef.current) clearSafetyCopy(copyKey)
        else writeSafetyCopy(copyKey, { version: res.version, stage: latest.current.stage, fields: latest.current.fields })
        if (mountedRef.current) {
          setDraft((d) => d && { ...d, version: res.version, updated_at: res.updated_at, persistence: res.persistence })
          setSaveState(dirtyRef.current ? 'saving' : 'saved')
        }
        return true
      } catch (err) {
        if (err instanceof EssayStudioError && (err.code === 'model_first' || err.code === 'tell_back_first' || err.code === 'opposing_view_first')) {
          // The server keeps the order: read the model, or state the other
          // side, before the essay itself. Nothing was changed; keep the
          // writing on this device and say what comes first.
          dirtyRef.current = true
          writeSafetyCopy(copyKey, { version: versionRef.current, stage: latest.current.stage, fields: latest.current.fields })
          if (mountedRef.current) {
            clearTimer()
            setSaveState('error')
            setNotice(t(err.code === 'model_first' ? 'essayStudio.modelFirst'
              : err.code === 'tell_back_first' ? 'essayStudio.tellBackFirst' : 'essayStudio.opposingFirst'))
          }
          return false
        }
        if (err instanceof EssayStudioError && err.status === 409) {
          await reloadAfterConflict()
          return false
        }
        if (err instanceof EssayStudioError && (err.status === 404 || err.status === 422)) {
          // Asking again cannot change this answer: the essay was finished or
          // removed elsewhere (404), or the server refused what was sent (422).
          // Stop retrying, keep the device copy, and put the writing where the
          // student can copy it. The next keystroke tries again.
          dirtyRef.current = true
          writeSafetyCopy(copyKey, { version: versionRef.current, stage: latest.current.stage, fields: latest.current.fields })
          if (mountedRef.current) {
            clearTimer()
            setSaveState('error')
            setNotice(t(err.status === 404 ? 'essayStudio.goneElsewhere' : 'essayStudio.saveRefused'))
            setConflictCopy(labelledCopy(latest.current.fields))
          }
          return false
        }
        // Not acknowledged: keep it, and keep the safety copy, and retry.
        dirtyRef.current = true
        writeSafetyCopy(copyKey, { version: versionRef.current, stage: latest.current.stage, fields: latest.current.fields })
        if (mountedRef.current) {
          setSaveState('error')
          if (err instanceof ParentalConsentRequiredError) setNotice(t('essayStudio.consentNeeded'))
          clearTimer()
          timerRef.current = setTimeout(() => { void saveRef.current() }, SAVE_RETRY_MS)
        }
        return false
      }
    })()
    inFlightRef.current = attempt
    const ok = await attempt
    if (inFlightRef.current === attempt) inFlightRef.current = null
    // Typing that arrived while the save was out goes in the next one.
    if (ok && dirtyRef.current && mountedRef.current && !timerRef.current) scheduleSave()
    return ok
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, studentName, draftId, reloadAfterConflict, copyKey, t])

  const saveRef = useRef(save)
  saveRef.current = save

  useEffect(() => {
    mountedRef.current = true
    void load()
    return () => {
      mountedRef.current = false
      clearTimer()
      // Whatever was typed in the last moment before closing still saves;
      // the safety copy stays until the server acknowledges it.
      if (dirtyRef.current) trackSaves(saveRef.current())
    }
  }, [load])

  /** Typed characters are a field's growth minus whatever the paste that
   *  caused this change put in; a deletion counts as nothing. */
  const countChange = (before: string, after: string) => {
    if (before === after) return
    const delta = after.length - before.length
    const pasted = pasteLenRef.current
    pasteLenRef.current = 0
    if (pasted > 0) {
      pastedRef.current += pasted
      typedRef.current += Math.max(0, delta - pasted)
    } else {
      typedRef.current += Math.max(0, delta)
    }
  }

  const onPaste = (e: ClipboardEvent<HTMLTextAreaElement | HTMLInputElement>) => {
    pasteLenRef.current = e.clipboardData?.getData('text')?.length ?? 0
  }

  const finished = draft?.status === 'finished'

  const goToStage = (s: EssayStage) => {
    if (finished || latest.current.stage === s) return
    setStage(s)
    latest.current = { ...latest.current, stage: s }
    markChanged()
  }

  const updateField = <K extends keyof EssayFields>(key: K, next: EssayFields[K], before: string, after: string) => {
    countChange(before, after)
    const f = { ...latest.current.fields, [key]: next }
    setFields(f)
    latest.current = { ...latest.current, fields: f }
    markChanged()
  }

  const onText = (key: Exclude<keyof EssayFields, 'plan'>) =>
    (e: ChangeEvent<HTMLTextAreaElement | HTMLInputElement>) => {
      const next = e.target.value
      updateField(key, next, latest.current.fields[key], next)
    }

  const onPoint = (i: number) => (e: ChangeEvent<HTMLInputElement>) => {
    const next = e.target.value
    const plan = [...latest.current.fields.plan]
    while (plan.length <= i) plan.push('')
    const before = plan[i]
    plan[i] = next
    updateField('plan', plan, before, next)
  }

  const addPoint = () => {
    const plan = [...latest.current.fields.plan]
    if (plan.length === 0) plan.push('')
    if (plan.length >= ESSAY_MAX_PLAN_POINTS) return
    plan.push('')
    const f = { ...latest.current.fields, plan }
    setFields(f)
    latest.current = { ...latest.current, fields: f }
  }

  const onDraftFocus = () => {
    const s = latest.current.stage
    goToStage(s === 'examine' || s === 'revise' ? 'revise' : 'draft')
  }

  // ── The small-screen switch keeps the editor exactly where it was ────────
  const showView = (v: View) => {
    if (v === view) return
    const ta = textareaRef.current
    if (view === 'draft' && ta) {
      editorMemory.current = {
        start: ta.selectionStart, end: ta.selectionEnd, scroll: ta.scrollTop,
        page: scrollRef.current?.scrollTop ?? 0,
      }
    }
    setView(v)
    if (v === 'coaching') setUnreadCoaching(false)
  }
  useLayoutEffect(() => {
    if (view !== 'draft' || !editorMemory.current) return
    const m = editorMemory.current
    const ta = textareaRef.current
    if (ta) {
      try { ta.setSelectionRange(m.start, m.end) } catch { /* not focusable yet */ }
      ta.scrollTop = m.scroll
    }
    if (scrollRef.current) scrollRef.current.scrollTop = m.page
    editorMemory.current = null
  }, [view])

  const askBede = async () => {
    setCoachBusy(true)
    setNotice(null)
    setSafeguardingMessage(null)
    try {
      const saved = await save()
      if (!saved) {
        if (mountedRef.current) setNotice((n) => n ?? t('essayStudio.saveFirst'))
        return
      }
      const res = await requestEssayCoaching(token, studentName, draftId, versionRef.current)
      if (!mountedRef.current) return
      if (res.safeguarding) {
        if (!res.redirect) supportiveRef.current = res.message
        setSafeguardingMessage(res.message)
        return
      }
      const coaching: EssayCoaching = res.coaching
      setDraft((d) => d && { ...d, coaching })
      const s = latest.current.stage
      if (s !== 'examine' && s !== 'revise' && s !== 'reflect') goToStage('examine')
      setAnnouncement(t('essayStudio.coachingReady'))
      // Below lg the coaching may be behind the switch: say it is ready and
      // offer it, but never move the student away from the draft.
      setUnreadCoaching(view === 'draft')
      // The next step is the draft's own field; read it without touching
      // anything the student is writing.
      try {
        const fresh = await getEssayDraft(token, studentName, draftId)
        if (mountedRef.current) setDraft((d) => d && { ...d, next_step: fresh.next_step, coaching: fresh.coaching ?? coaching })
      } catch { /* the coaching itself is already shown */ }
    } catch (err) {
      if (!mountedRef.current) return
      if (err instanceof EssayStudioError && err.code === 'coaching_in_progress') setNotice(t('essayStudio.stillReading'))
      else if (err instanceof EssayStudioError && err.status === 409) await reloadAfterConflict()
      else if (err instanceof ParentalConsentRequiredError) setNotice(t('essayStudio.consentNeeded'))
      else if (err instanceof EssayStudioError && err.status === 429) setNotice(t('essayStudio.rateLimited'))
      else if (err instanceof EssayStudioError && err.status === 503) setNotice(t('essayStudio.unavailable'))
      else setNotice(t('essayStudio.coachFailed'))
    } finally {
      if (mountedRef.current) setCoachBusy(false)
    }
  }

  /** "Finish for today": closes only once the server has the writing. */
  const finishForToday = async () => {
    const ok = await save()
    if (ok) { onClose(); return }
    if (mountedRef.current) setNotice((n) => n ?? t('essayStudio.notSavedYet'))
  }

  const markComplete = async () => {
    setCompleteBusy(true)
    setNotice(null)
    try {
      const saved = await save()
      if (!saved) { setNotice((n) => n ?? t('essayStudio.saveFirst')); return }
      const { safeguarding, message, ...d } = await completeEssayDraft(token, studentName, draftId)
      if (!mountedRef.current) return
      // A supportive reply coaching already gave stays when this one carries
      // none; an ordinary "back to the lesson" redirect does not.
      setSafeguardingMessage(safeguarding && message ? message : supportiveRef.current)
      clearTimer()
      clearSafetyCopy(copyKey)
      applyDraft(d)
      setAnnouncement(t('essayStudio.completed'))
    } catch (err) {
      if (!mountedRef.current) return
      if (err instanceof ParentalConsentRequiredError) setNotice(t('essayStudio.consentNeeded'))
      else setNotice(t('essayStudio.completeFailed'))
    } finally {
      if (mountedRef.current) setCompleteBusy(false)
    }
  }

  // Grades 3-5: reading the model comes first, and the server keeps it so.
  const markModelRead = () => {
    modelReadRef.current = true
    setDraft((d) => d && { ...d, model_read: true })
    dirtyRef.current = true
    void saveRef.current()
  }
  const [supportBusy, setSupportBusy] = useState(false)
  const stepSupport = async (direction: 'more_help' | 'try_myself') => {
    setSupportBusy(true)
    try {
      const res = await stepEssaySupport(token, studentName, draftId, direction)
      if (mountedRef.current) {
        setDraft((d) => d && { ...d, structure_labels: res.structure_labels, starting_ideas: res.starting_ideas })
      }
    } catch { /* the prompts simply stay as they were */ } finally {
      if (mountedRef.current) setSupportBusy(false)
    }
  }

  const statusText = saveState === 'saving' ? t('essayStudio.saving')
    : saveState === 'saved' ? t('essayStudio.saved')
      : saveState === 'error' ? t('essayStudio.saveFailed') : ''

  const usesOpposing = draft?.uses_opposing_view ?? false
  const grammar = draft?.grammar_stage ?? false
  const isFable = draft?.exercise === 'fable'
  // The essay itself waits until the model is read (grades 3-5) and the other
  // side is stated (refutation, thesis). Writing already there is never locked.
  const writeLock: string | null = finished || fields.text.trim() ? null
    : grammar && !draft?.model_read ? t('essayStudio.modelFirst')
      : isFable && !fields.model_observation.trim() ? t('essayStudio.tellBackFirst')
      : usesOpposing && !fields.opposing_view.trim() ? t('essayStudio.opposingFirst') : null
  const partLabel = (p: Part) => t(grammar ? `essayStudio.partGrammar.${p}` : `essayStudio.part.${p}`)
  const supportButtons = !finished && (
    <div role="group" aria-label={t('essayStudio.supportLabel')} className="flex flex-wrap gap-2" data-testid="essay-support-buttons">
      <button type="button" disabled={supportBusy} onClick={() => void stepSupport('more_help')}
        className="min-h-[44px] rounded-lg border border-sage-300 bg-white px-3 py-2 text-sm font-medium text-navy-700 hover:bg-sage-50 disabled:opacity-60">
        {t('essayStudio.moreHelp')}
      </button>
      <button type="button" disabled={supportBusy} onClick={() => void stepSupport('try_myself')}
        className="min-h-[44px] rounded-lg border border-sage-300 bg-white px-3 py-2 text-sm font-medium text-navy-700 hover:bg-sage-50 disabled:opacity-60">
        {t('essayStudio.tryMyself')}
      </button>
    </div>
  )
  const part = partOf(stage)
  const goToPart = (p: Part) => {
    if (view === 'coaching') showView('draft')
    goToStage(p === 'ready' ? 'task' : p === 'write' ? (draft?.coaching ? 'revise' : 'draft') : 'reflect')
    scrollRef.current?.scrollTo?.({ top: 0 })
  }
  const textClass = 'text-base leading-[var(--bede-line-height,1.625)]'
  const inputClass = `mt-1 w-full rounded-lg border border-sage-300 bg-white px-3 py-2 focus:outline-none focus:ring-2 focus:ring-sage-400 read-only:bg-gray-50 ${textClass}`
  const card = 'rounded-lg border border-sage-200 bg-white p-4'
  const navButton = 'inline-flex min-h-[44px] items-center gap-1 rounded-lg px-4 py-2 text-sm font-medium'
  const planInputs = Math.max(1, fields.plan.length)
  const coaching = draft?.coaching ?? null

  return (
    <div
      role="dialog" aria-modal="true" aria-label={t('essayStudio.title')}
      className={`fixed inset-0 z-40 flex flex-col bg-parchment-50 ${cramped ? 'overflow-y-auto' : 'overflow-hidden short:overflow-y-auto'}`}
      data-cramped={cramped ? 'true' : undefined}
    >
      {/* Same frame as the K-2 routines (RoutineShell): the right padding
          keeps everything clear of the floating text-size button. */}
      <header className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-sage-200 bg-white py-2 pl-3 sm:pl-4 short:py-1">
        <div className="order-1 min-w-0 flex-1 pr-16">
          <h2 className="text-base font-semibold text-navy-700">{t('essayStudio.title')}</h2>
        </div>
        <p className="order-3 w-full text-xs text-gray-600">{t('essayStudio.promise')}</p>
        <button
          type="button" onClick={onClose} aria-label={t('routine.back')} title={t('routine.back')}
          className="order-2 flex min-h-14 min-w-14 items-center justify-center rounded-lg text-gray-500 hover:bg-gray-100"
        >
          <X size={20} />
        </button>
        {loadState === 'ready' && !finished && (
          <nav className="order-4 w-full" aria-label={t('essayStudio.partsLabel')}>
            <ol className="flex flex-wrap gap-1.5">
              {PARTS.map((p, i) => (
                <li key={p} className="min-w-0 flex-1 basis-0">
                  <button
                    type="button" onClick={() => goToPart(p)}
                    aria-current={part === p ? 'step' : undefined}
                    className={`min-h-[44px] w-full rounded-lg px-2 py-1 text-sm font-medium ${
                      part === p ? 'border-b-2 border-navy-700 bg-navy-50 text-navy-800' : 'bg-transparent text-gray-600 hover:bg-gray-100'
                    }`}
                  >
                    <span className="mr-1 opacity-70">{i + 1}</span>{partLabel(p)}
                  </button>
                </li>
              ))}
            </ol>
          </nav>
        )}
      </header>

      {/* Coaching arriving, and the essay being marked complete. Polite, so a
          student mid-sentence is never interrupted. */}
      <div className="sr-only" aria-live="polite" data-testid="essay-announcement">{announcement}</div>

      {loadState === 'loading' && (
        <div className="flex flex-1 items-center justify-center gap-2 text-sm text-gray-600">
          <Loader2 size={18} className="motion-safe:animate-spin" /> {t('essayStudio.loading')}
        </div>
      )}
      {loadState === 'error' && (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 text-center">
          <p className="text-sm text-gray-700">{t('essayStudio.loadError')}</p>
          <button type="button" onClick={() => void load()} className="min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600">
            {t('essayStudio.tryAgain')}
          </button>
        </div>
      )}

      {loadState === 'ready' && draft && (
        <>
          <div ref={scrollRef} className={cramped ? 'flex-none overflow-visible' : 'flex-1 overflow-y-auto overflow-x-hidden short:flex-none short:overflow-visible'}>
            <div className={`mx-auto w-full px-4 py-4 short:py-2 ${part === 'write' && !finished ? 'max-w-6xl' : 'max-w-2xl'}`}>
              {draft.persistence === 'session' && (
                <p className="mb-3 rounded-lg border border-navy-200 bg-navy-50 px-3 py-2 text-sm text-gray-800" data-testid="essay-session-only">
                  {t('essayStudio.sessionOnly')}
                </p>
              )}
              {notice && (
                <p role="status" className="mb-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-gray-800" data-testid="essay-notice">
                  {notice}
                </p>
              )}
              {conflictCopy && (
                <div className="mb-3 rounded-lg border border-amber-300 bg-white p-3" data-testid="essay-conflict-copy">
                  <label htmlFor={`${ids}-conflict`} className="text-sm font-semibold text-navy-700">{t('essayStudio.conflictCopyLabel')}</label>
                  <textarea id={`${ids}-conflict`} readOnly value={conflictCopy} rows={5} className={`${inputClass} bg-gray-50`} />
                  <button
                    type="button" onClick={() => { setConflictCopy(null); clearSafetyCopy(copyKey) }}
                    className="mt-2 min-h-[44px] rounded-lg border border-sage-300 px-3 py-2 text-sm font-medium text-navy-700 hover:bg-sage-50"
                  >
                    {t('essayStudio.conflictCopyClose')}
                  </button>
                </div>
              )}
              {finished && (
                <p className="mb-3 rounded-lg border border-sage-300 bg-sage-50 px-3 py-2 text-sm text-gray-800">{t('essayStudio.completed')}</p>
              )}
              {finished && safeguardingMessage && (
                <p ref={showFinishedMessage} role="alert" className={`mb-3 rounded-lg bg-parchment-100 px-3 py-2 text-gray-800 ${textClass}`} data-testid="essay-finished-safeguarding">{safeguardingMessage}</p>
              )}

              {/* The question, once. */}
              <section aria-labelledby={`${ids}-q`} className="mb-3 rounded-lg border-l-[3px] border-navy-400 bg-white px-4 py-3">
                <h3 id={`${ids}-q`} className="text-xs font-semibold uppercase tracking-wide text-gray-600">{t('essayStudio.taskHeading')}</h3>
                <p className={`text-gray-900 ${textClass}`} data-testid="essay-question">{draft.prompt || t('essayStudio.taskNone')}</p>
              </section>

              {/* Step 1: get ready. Hidden, not unmounted, on the other steps. */}
              <div className={part === 'ready' && !finished ? 'space-y-3' : 'hidden'} data-testid="essay-part-ready">
                {/* A child drawing with a pencil, in pencil, with a classical motto. */}
                <EssayArt />
                {/* The model is the student's own book: a separate, labelled
                    panel holding their notes about it, never model text in
                    the draft. */}
                <Section id={`${ids}-section-model`} title={t('essayStudio.modelHeading')} className={`${card} bg-parchment-100`} testId="essay-model-panel">
                  <p className={`mb-2 text-gray-700 ${textClass}`}>{t(grammar ? 'essayStudio.modelIntroGrammar' : 'essayStudio.modelIntro')}</p>
                  <label htmlFor={`${ids}-model-source`} className="block text-sm font-medium text-gray-700">{t('essayStudio.modelSource')}</label>
                  <input
                    id={`${ids}-model-source`} type="text" value={fields.model_source} readOnly={finished}
                    maxLength={SHORT_FIELD_MAX_CHARS} placeholder={t('essayStudio.modelSourcePlaceholder')}
                    onChange={onText('model_source')} onPaste={onPaste} onFocus={() => goToStage('model')}
                    className={`${inputClass} min-h-[44px]`}
                  />
                  {grammar && !finished && (
                    draft.model_read
                      ? <p className="mt-3 text-sm text-sage-800" data-testid="essay-model-read">{t('essayStudio.modelReadDone')}</p>
                      : (
                        <button type="button" onClick={markModelRead} data-testid="essay-model-read-button"
                          className="mt-3 min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600">
                          {t('essayStudio.modelReadButton')}
                        </button>
                      )
                  )}
                  <label htmlFor={`${ids}-model-obs`} className="mt-3 block text-sm font-medium text-gray-700">{isFable && draft.tell_back_prompt ? draft.tell_back_prompt : t('essayStudio.modelObservation')}</label>
                  <textarea
                    id={`${ids}-model-obs`} value={fields.model_observation} readOnly={finished} rows={2}
                    maxLength={LONG_FIELD_MAX_CHARS}
                    onChange={onText('model_observation')} onPaste={onPaste} onFocus={() => goToStage('model')}
                    className={inputClass}
                  />
                </Section>

                {!grammar && <Section id={`${ids}-section-position`} title={t('essayStudio.positionHeading')} className={card}>
                  <label htmlFor={`${ids}-position`} className="block text-sm text-gray-600">{t('essayStudio.positionLabel')}</label>
                  <textarea
                    id={`${ids}-position`} value={fields.position} readOnly={finished} rows={2}
                    maxLength={LONG_FIELD_MAX_CHARS}
                    onChange={onText('position')} onPaste={onPaste} onFocus={() => goToStage('position')}
                    className={inputClass}
                  />
                </Section>}

                {usesOpposing && (
                  <Section id={`${ids}-section-opposing`} title={t(draft.exercise === 'refutation' ? 'essayStudio.opposingHeadingRefutation' : 'essayStudio.opposingHeading')} className={card}>
                    <label htmlFor={`${ids}-opposing`} className="block text-sm text-gray-600">{t(draft.exercise === 'refutation' ? 'essayStudio.opposingLabelRefutation' : 'essayStudio.opposingLabel')}</label>
                    <textarea
                      id={`${ids}-opposing`} value={fields.opposing_view} readOnly={finished} rows={2}
                      maxLength={LONG_FIELD_MAX_CHARS}
                      onChange={onText('opposing_view')} onPaste={onPaste} onFocus={() => goToStage('position')}
                      className={inputClass}
                    />
                  </Section>
                )}

                <Section id={`${ids}-section-plan`} title={t(grammar ? 'essayStudio.planHeadingGrammar' : 'essayStudio.planHeading')} className={card}>
                  {(draft.structure_labels?.length ?? 0) > 0 && (
                    <div className="mb-3" data-testid="essay-structure-labels">
                      <p className="text-sm text-gray-600">{t('essayStudio.structureIntro')}</p>
                      <ul className="mt-1 list-disc space-y-0.5 pl-5">
                        {draft.structure_labels!.map((q) => <li key={q} className={`text-gray-800 ${textClass}`}>{q}</li>)}
                      </ul>
                    </div>
                  )}
                  {(draft.starting_ideas?.length ?? 0) > 0 && (
                    <div className="mb-3" data-testid="essay-starting-ideas">
                      <p className="text-sm text-gray-600">{t('essayStudio.ideasIntro')}</p>
                      <ul className="mt-1 list-disc space-y-0.5 pl-5">
                        {draft.starting_ideas!.map((q) => <li key={q} className={`text-gray-800 ${textClass}`}>{q}</li>)}
                      </ul>
                    </div>
                  )}
                  <ol className="space-y-2">
                    {Array.from({ length: planInputs }, (_, i) => (
                      <li key={i}>
                        <label className="sr-only" htmlFor={`${ids}-point-${i}`}>{t('essayStudio.planPoint', { n: i + 1 })}</label>
                        <div className="flex items-center gap-2">
                          <span aria-hidden="true" className="w-5 text-right text-sm text-gray-500">{i + 1}.</span>
                          <input
                            id={`${ids}-point-${i}`} type="text" value={fields.plan[i] ?? ''} readOnly={finished}
                            maxLength={SHORT_FIELD_MAX_CHARS}
                            onChange={onPoint(i)} onPaste={onPaste} onFocus={() => goToStage('plan')}
                            className={`${inputClass} mt-0 min-h-[44px]`}
                          />
                        </div>
                      </li>
                    ))}
                  </ol>
                  {!finished && planInputs < ESSAY_MAX_PLAN_POINTS && (
                    <button type="button" onClick={addPoint} className="mt-2 inline-flex min-h-[44px] items-center gap-1 rounded-lg px-3 py-2 text-sm font-medium text-sage-700 hover:bg-sage-50">
                      <Plus size={16} /> {t('essayStudio.addPoint')}
                    </button>
                  )}
                </Section>
                {supportButtons}
              </div>

              {/* Step 2: write, with Bede beside the draft. Always mounted, so
                  the editor keeps its text, cursor and scroll. */}
              <div className={part === 'write' || finished ? '' : 'hidden'} data-testid="essay-part-write">
                {!finished && (
                  <div role="group" aria-label={t('essayStudio.viewLabel')} className="mb-3 flex gap-2 lg:hidden" data-testid="essay-view-switch">
                    {(['draft', 'coaching'] as View[]).map((v) => (
                      <button
                        key={v} type="button"
                        aria-pressed={view === v}
                        aria-controls={v === 'draft' ? draftPanelId : coachingPanelId}
                        onClick={() => showView(v)}
                        className={`min-h-[44px] flex-1 rounded-lg px-3 py-2 text-sm font-medium ${
                          view === v ? 'border border-navy-500 bg-navy-50 text-navy-800' : 'border border-sage-300 bg-white text-navy-700 hover:bg-sage-50'
                        }`}
                      >
                        {t(v === 'draft' ? 'essayStudio.viewDraft' : 'essayStudio.viewCoaching')}
                        {v === 'coaching' && unreadCoaching && (
                          <span className="ml-2 rounded-full bg-amber-300 px-2 py-0.5 text-xs text-navy-800">{t('essayStudio.newCoaching')}</span>
                        )}
                      </button>
                    ))}
                  </div>
                )}

                <div className={finished ? '' : 'lg:grid lg:grid-cols-[minmax(0,1fr)_20rem] lg:gap-6'}>
                  <div id={draftPanelId} className={`${view === 'draft' || finished ? '' : 'hidden'} min-w-0 lg:block`} data-testid="essay-draft-panel">
                    <section>
                      <div className="mb-1 flex items-baseline justify-between gap-2">
                        <label htmlFor={`${ids}-text`} className="text-sm font-semibold text-navy-700">{t('essayStudio.draftLabel')}</label>
                        <span className="text-xs text-gray-600">{t('essayStudio.wordCount', { count: countWords(fields.text) })}</span>
                      </div>
                      {writeLock && (
                        <p className="mb-2 rounded-lg border border-navy-200 bg-navy-50 px-3 py-2 text-sm text-gray-800" data-testid="essay-write-lock">{writeLock}</p>
                      )}
                      {grammar && (draft.structure_labels?.length ?? 0) > 0 && (
                        <ul className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-sm text-gray-700" data-testid="essay-write-prompts">
                          {draft.structure_labels!.map((q) => <li key={q}>{q}</li>)}
                        </ul>
                      )}
                      <textarea
                        ref={textareaRef}
                        id={`${ids}-text`} value={fields.text} readOnly={finished || !!writeLock}
                        maxLength={ESSAY_MAX_CHARS}
                        onChange={onText('text')} onPaste={onPaste} onFocus={onDraftFocus}
                        placeholder={t('essayStudio.draftPlaceholder')}
                        rows={14}
                        className={`block min-h-[14rem] w-full resize-y lg:min-h-[60vh] rounded-lg border border-sage-300 bg-white px-3 py-2 focus:outline-none focus:ring-2 focus:ring-sage-400 read-only:bg-gray-50 short:min-h-[8rem] ${textClass}`}
                      />
                    </section>
                    <div className="mt-3">{supportButtons}</div>
                  </div>

                  {!finished && (
                    <div id={coachingPanelId} className={`${view === 'coaching' ? '' : 'hidden'} min-w-0 lg:block`} data-testid="essay-coaching-panel">
                      <section aria-labelledby={`${ids}-coach-heading`} className={`${card} lg:sticky lg:top-0`}>
                        <h3 id={`${ids}-coach-heading`} className="text-sm font-semibold text-navy-700">{t('essayStudio.coachingHeading')}</h3>
                        <p className="mb-2 text-xs text-gray-600" data-testid="essay-formative">{t('essayStudio.formative')}</p>
                        {safeguardingMessage && (
                          <p className={`mb-2 rounded-lg bg-parchment-100 px-3 py-2 text-gray-800 ${textClass}`} data-testid="essay-safeguarding">{safeguardingMessage}</p>
                        )}
                        {!coaching && !safeguardingMessage && (
                          <p className={`text-gray-700 ${textClass}`}>{t('essayStudio.coachingEmpty')}</p>
                        )}
                        {coaching && !safeguardingMessage && (
                          <CoachingView coaching={coaching} stale={coaching.draft_version < versionRef.current} textClass={textClass} />
                        )}
                        <button
                          type="button" onClick={() => void askBede()} disabled={coachBusy || completeBusy}
                          className="mt-3 inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-lg border border-navy-300 bg-white px-4 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50 disabled:opacity-60"
                        >
                          {coachBusy && <Loader2 size={16} className="motion-safe:animate-spin" />}
                          {coachBusy ? t('essayStudio.asking') : t('essayStudio.ask')}
                        </button>
                      </section>
                    </div>
                  )}
                </div>
              </div>

              {/* Step 3: check it, with questions the app wrote, not a model. */}
              <div className={part === 'check' && !finished ? 'space-y-3' : 'hidden'} data-testid="essay-part-check">
                <Section id={`${ids}-section-reflect`} title={t('essayStudio.reflectHeading')} className={card}>
                  {draft.read_aloud_prompt
                    ? <p className={`mb-2 font-medium text-gray-800 ${textClass}`} data-testid="essay-read-aloud">{draft.read_aloud_prompt}</p>
                    : <p className={`mb-2 text-gray-700 ${textClass}`}>{t('essayStudio.reflectIntro')}</p>}
                  {draft.reflect_questions?.length > 0 && (
                    <ol className="mb-3 list-decimal space-y-1 pl-5" data-testid="essay-reflect-questions">
                      {draft.reflect_questions.map((q) => <li key={q} className={`text-gray-800 ${textClass}`}>{q}</li>)}
                    </ol>
                  )}
                  <label htmlFor={`${ids}-reflection`} className="block text-sm font-medium text-gray-700">{t('essayStudio.reflectLabel')}</label>
                  <textarea
                    id={`${ids}-reflection`} value={fields.reflection} readOnly={finished} rows={3}
                    maxLength={LONG_FIELD_MAX_CHARS}
                    onChange={onText('reflection')} onPaste={onPaste} onFocus={() => goToStage('reflect')}
                    className={inputClass}
                  />
                  {draft.optional_follow_up && (
                    <p className={`mt-3 text-gray-700 ${textClass}`} data-testid="essay-optional-follow-up">{draft.optional_follow_up}</p>
                  )}
                </Section>
                {supportButtons}
              </div>
            </div>
          </div>

          <footer className="flex flex-wrap items-center gap-2 border-t border-sage-200 bg-white px-4 py-2 short:py-1">
            {!finished && part !== 'ready' && (
              <button type="button" onClick={() => goToPart(part === 'check' ? 'write' : 'ready')}
                className={`${navButton} border border-sage-300 bg-white text-navy-700 hover:bg-sage-50`}>
                <ChevronLeft size={16} /> {t('essayStudio.back')}
              </button>
            )}
            <p className="min-w-0 flex-1 text-xs text-gray-700" aria-live="polite" data-testid="essay-save-status">{statusText}</p>
            {!finished && (
              <>
                <button
                  type="button" onClick={() => void finishForToday()}
                  className={`${navButton} border border-sage-300 bg-white text-navy-700 hover:bg-sage-50`}
                >
                  {t('essayStudio.finishToday')}
                </button>
                {part === 'check' ? (
                  <button
                    type="button" onClick={() => void markComplete()} disabled={completeBusy || coachBusy}
                    className={`${navButton} basis-full justify-center bg-sage-600 text-white hover:bg-sage-700 disabled:opacity-50 sm:basis-auto`}
                  >
                    {completeBusy ? t('essayStudio.completing') : t('essayStudio.markComplete')}
                  </button>
                ) : (
                  <button type="button" onClick={() => goToPart(part === 'ready' ? 'write' : 'check')}
                    className={`${navButton} basis-full justify-center bg-navy-700 text-white hover:bg-navy-600 sm:basis-auto`}>
                    {t(part === 'ready' ? 'essayStudio.toWrite' : 'essayStudio.toCheck')} <ChevronRight size={16} />
                  </button>
                )}
              </>
            )}
          </footer>
        </>
      )}
    </div>
  )
}

function Section({ id, title, className, children, testId }: {
  id: string; title: string; className: string; children: ReactNode; testId?: string
}) {
  return (
    <section id={id} aria-labelledby={`${id}-h`} className={className} data-testid={testId}>
      <h3 id={`${id}-h`} className="mb-1 text-base font-semibold text-navy-700">{title}</h3>
      {children}
    </section>
  )
}

/** Bede's latest suggestion: what it is about, one note, one question.
 *  Read-only: nothing here can be copied into the essay by a control. Also
 *  used by the parent's view on Progress. */
export function CoachingView({ coaching, stale = false, textClass = 'text-sm leading-[var(--bede-line-height,1.625)]' }: {
  coaching: EssayCoaching
  stale?: boolean
  textClass?: string
}) {
  const { t } = useTranslation()
  return (
    <div data-testid="essay-coaching">
      {stale && <p className="mb-2 text-xs italic text-gray-600">{t('essayStudio.olderCoaching')}</p>}
      <div className="rounded-lg border-l-[3px] border-amber-400 bg-amber-50/70 px-3 py-2">
        <p className="text-xs font-semibold text-navy-700">{coaching.label}</p>
        <p className={`text-gray-800 ${textClass}`}>{coaching.note}</p>
        {coaching.question && <p className={`mt-1 font-medium text-navy-800 ${textClass}`}>{coaching.question}</p>}
      </div>
    </div>
  )
}
