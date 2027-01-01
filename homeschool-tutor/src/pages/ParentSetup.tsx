import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router'
import { useTranslation, Trans } from 'react-i18next'
import { CalendarDays, BarChart2, Plus, Trash2, Mic, CheckCircle, ChevronDown, ChevronUp, Database, Shield, Users, Loader2, DollarSign, KeyRound, AlertTriangle, BookMarked, X } from 'lucide-react'
import { startLesson } from '../utils/todayPlan'
import { useSessionStore } from '../store/sessionStore'
import type { Subject, GradeStage, SessionConfig, TermSchedule, CoreArea, CompanionMode, LessonResume, PracticeOffers, HandwritingScript, OratorPassage } from '../types'
import { DEFAULT_HANDWRITING_SCRIPT, DEFAULT_PRACTICE_OFFERS, HANDWRITING_SCRIPTS, PRACTICE_OFFERS } from '../types'
import { SUBJECTS, SUBJECT_MAP, CORE_AREAS, BIBLE_TRANSLATIONS, CURRICULUM_RESOURCE_SUGGESTIONS, CHARACTER_VIRTUE_SUGGESTIONS, LEARNING_SUPPORT_SUGGESTIONS } from '../types'
import { capForStudyMinutes, studyMinutesWithinCap, cleanSprintMinutes, SPRINT_MINUTES_OPTIONS, type SprintMinutes } from '../utils/gradeTimer'
import { licenseTierLabel } from '../utils/licenseTierLabel'
import { DEFAULT_MASTERY_CYCLE_DAYS } from '../utils/masteryCycle'
import VoiceEnrollment from '../components/VoiceEnrollment'
import Grade8CourseControls from '../components/Grade8CourseControls'
import UpperCourseControls, { UPPER_GRADES } from '../components/UpperCourseControls'
import { getGrade8Release, getUpperRelease } from '../services/api'
import ChildPinSettings from '../components/ChildPinSettings'
import RecitationPassagePicker from '../components/RecitationPassagePicker'
import OratorPassagesEditor from '../components/OratorPassagesEditor'
import ParentSecuritySettings from '../components/ParentSecuritySettings'
import DeviceSettings from '../components/DeviceSettings'
import OpenSessions from '../components/OpenSessions'
import LicenseSettings from '../components/LicenseSettings'
import ParentGreetingSettings from '../components/ParentGreetingSettings'
import { useParentName } from '../hooks/useParentName'
import AIProviderSettings from '../components/AIProviderSettings'
import BackupNotice from '../components/BackupNotice'
import VoiceStatusNotice from '../components/VoiceStatusNotice'
import PilotOwnerPanel from '../components/PilotOwnerPanel'
import AgenticLoopInsights from '../components/AgenticLoopInsights'
import { listVoiceProfiles } from '../services/voiceApi'
import {
  fetchSystemStatus, isFeedbackEnabled, listPodConfigs, savePodConfigs, configVersionsOf,
  ConsentNoticeChangedError, PodConfigChangedError, type ConfigVersions, type SystemStatus,
} from '../services/api'
import ConsentBanner, { ConsentNoticeDisclosure } from '../components/ConsentBanner'
import { useHouseholdConsent } from '../hooks/useHouseholdConsent'
import { tickRequiredToSave } from '../utils/consent'
import BetaIntakeModal from '../components/BetaIntakeModal'
import { FAMILY_GRADES, stageForGrade } from '../utils/gradeStage'
import { DEFAULT_ESSAY_RHETORIC_FROM_GRADE, ESSAY_RHETORIC_GRADES, cleanEssayRhetoricGrade, isEssayGrammarGrade, isEssayStudioGrade } from '../utils/essayRhetoric'
import FaithTraditionSelect from '../components/FaithTraditionSelect'

// label is a numeric grade range, not a translated word — same across
// locales. descriptionKey resolves through i18n at render time since this
// array is module-level (no hook context to call t() here directly).
const GRADE_STAGES: Array<{ label: string; value: GradeStage; descriptionKey: string; emoji: string }> = [
  { label: 'K–2', value: 'K-2', descriptionKey: 'parentSetup.stageDescGrammar', emoji: '🌱' },
  { label: '3–5', value: '3-5', descriptionKey: 'parentSetup.stageDescLogic', emoji: '🔭' },
  { label: '6–12', value: '6-8', descriptionKey: 'parentSetup.stageDescRhetoric', emoji: '🎓' },
]

// One "pick up where we left off" row in the form. `subject` is '' until the
// parent picks one, and the picker only ever offers subjects already
// selected for this student — a resume note can never introduce a topic
// outside what Bede teaches (the backend enforces the same thing; see
// models/schemas.py's SessionConfig._validate_lesson_resume).
interface ResumeForm {
  subject: Subject | ''
  stopped_at: string
  next_step: string
  sticking_point: string
  recorded_on: string
}

const blankResume = (): ResumeForm => ({
  subject: '',
  stopped_at: '',
  next_step: '',
  sticking_point: '',
  recorded_on: '',
})

// Subjects a family opts INTO, never receives by default. Everything else
// is the Mater Amabilis core rotation that "Full Daily Plan" has always
// meant. The classical languages and Logic are real electives most
// families won't run: auto-selecting them would silently add 35 minutes to
// every new student's day and put Latin in front of a family that never
// asked for it, which is the opposite of the opt-in promise those subjects
// are documented with. `free_study` was already excluded for its own
// reasons and keeps that behavior.
const ELECTIVE_SUBJECTS: Subject[] = ['latin', 'greek', 'logic', 'free_study', 'spanish', 'computing', 'movement_health']
// Always part of a saved plan (owner ruling 2026-11-29: the arts are
// mandatory). Art & Music carries picture study, composer study and
// Shakespeare recitation. The card cannot be unticked, every preset includes
// it, and POST /pod/configs adds it back to any plan that lacks it.
export const MANDATORY_SUBJECTS: readonly Subject[] = ['art_music']
const withMandatory = (subjects: Subject[]): Subject[] =>
  [...subjects, ...MANDATORY_SUBJECTS.filter((m) => !subjects.includes(m))]
const DEFAULT_SUBJECTS: Subject[] = SUBJECTS
  .filter((s) => !ELECTIVE_SUBJECTS.includes(s.id))
  .map((s) => s.id)

// Logic is the app's only stage-gated subject: formal reasoning before the
// Logic stage is the premature abstraction classical education warns
// against, so a K-2 student is never offered the card. The backend drops
// it independently (SessionConfig._validate_logic_stage) — this is the
// UI's half of that gate, not the whole of it.
const subjectsForStage = (stage: GradeStage) =>
  SUBJECTS.filter((s) => s.id !== 'logic' || stage !== 'K-2')

// A "start here" preset, not a lock — picking one fills in selected_subjects
// and session_cap_minutes as sensible defaults; both remain freely editable
// afterward via their own controls below. Meets a family where they are:
// new to homeschooling or easing into AI deliberately (book_companion),
// wanting a bit more structure (guided), or ready for the full rotation
// (full_plan — matches blankStudent()'s existing default exactly, so
// picking it after another preset restores today's original behavior).
// See models/schemas.py's CompanionMode for the backend-side rationale —
// full_plan also changes nothing about Bede's own tutoring prompt; the
// other two lightly reframe it (services/ai_service.py's _companion_mode_note).
// Minutes of instruction a subject list actually asks for.
const studyMinutesFor = (subjects: Subject[]) =>
  subjects.reduce((acc, id) => acc + (SUBJECT_MAP[id]?.durationMin ?? 0), 0)

const COMPANION_MODES: Array<{
  value: CompanionMode
  labelKey: string
  descriptionKey: string
  emoji: string
  subjects: Subject[]
  sessionCapMinutes: number
}> = [
  // Mathematics is in EVERY preset, deliberately. It is foundational, and
  // it is also the only subject carrying Bede's full diagnostic engine
  // (services/diagnostic/) — a family on a lighter preset was previously
  // getting no math and therefore no real mastery signal at all, which
  // made "mastery-based outcome" untrue for exactly the families most
  // likely to need the reassurance.
  //
  // Every cap below is DERIVED from its own subject list rather than typed
  // in, so intent and capacity are equal by construction. Before this they
  // were independent literals and had silently diverged: full_plan asked
  // for 185 minutes of subjects inside a 120-minute cap.
  {
    value: 'book_companion',
    labelKey: 'parentSetup.companionModeBookCompanion',
    descriptionKey: 'parentSetup.companionModeBookCompanionDesc',
    emoji: '📖',
    subjects: ['living_books', 'morning_time', 'mathematics', 'art_music'],
    sessionCapMinutes: capForStudyMinutes(studyMinutesFor(['living_books', 'morning_time', 'mathematics', 'art_music'])),
  },
  {
    value: 'guided',
    labelKey: 'parentSetup.companionModeGuided',
    descriptionKey: 'parentSetup.companionModeGuidedDesc',
    emoji: '🧭',
    subjects: ['living_books', 'morning_time', 'mathematics', 'language_arts', 'nature_study', 'art_music'],
    sessionCapMinutes: capForStudyMinutes(
      studyMinutesFor(['living_books', 'morning_time', 'mathematics', 'language_arts', 'nature_study', 'art_music']),
    ),
  },
  {
    value: 'full_plan',
    labelKey: 'parentSetup.companionModeFullPlan',
    descriptionKey: 'parentSetup.companionModeFullPlanDesc',
    emoji: '🗓️',
    subjects: DEFAULT_SUBJECTS,
    sessionCapMinutes: capForStudyMinutes(studyMinutesFor(DEFAULT_SUBJECTS)),
  },
]

interface StudentForm {
  student_name: string
  preferred_name: string
  name_pronunciation: string
  reply_depth: 'auto' | 'quicker' | 'deeper'
  student_reply_choice: boolean
  grade: string
  grade_stage: GradeStage
  // Biological sex, not "gender identity" — see types/index.ts's
  // SessionConfig.sex. '' means unset; only required when systemStatus's
  // locale is a grammatically gendered language (see requireSex below).
  sex: '' | 'male' | 'female'
  companion_mode: CompanionMode
  selected_subjects: Subject[]
  lesson_focus: string
  faith_emphasis: string
  current_unit: string
  grade8_curriculum?: SessionConfig['grade8_curriculum']
  upper_curriculum?: SessionConfig['upper_curriculum']
  faith_tradition: string
  bible_translation: string
  // Comma-separated in the form, same convention as term_topics; parsed to
  // string[] on save (up to 6 — see models/schemas.py's
  // _validate_curriculum_resources).
  curriculum_resources: string
  // Comma-separated, same editing convention as curriculum_resources above
  // (up to 12 — see models/schemas.py's _validate_character_virtues). A
  // family's or school's own character-formation program.
  character_virtues: string
  // Comma-separated, same editing convention as curriculum_resources and
  // term_topics above. What the parent says helps this child.
  learning_support: string
  letter_spacing: 'normal' | 'wide' | 'wider'
  line_spacing: 'normal' | 'relaxed' | 'loose'
  frequent_break_offers: boolean
  sprint_minutes: SprintMinutes | null
  // Grades 6-12 only: where Essay Studio's rhetoric stage begins (6-12).
  essay_rhetoric_from_grade: number
  // Art & Music's Shakespeare passage; '' means the grade's default.
  recitation_passage: string
  // Orator's Studio (grades 3-12): passages pasted for this student.
  orator_passages: OratorPassage[]
  essay_ready_to_write: boolean
  // K-2 only: which practice rounds Bede may offer (decision 40(a)).
  practice_offers: PracticeOffers
  // K-2 only: the letter shapes Letter Time teaches (decision 40(c)).
  handwriting_script: HandwritingScript
  // Keep this child's lesson conversations for the parent's review. Off
  // unless the parent ticks it; the server reads the saved value.
  save_lesson_conversations: boolean
  voice_required: boolean
  appearance_locked: boolean
  session_cap_minutes: number
  screen_time_limit_enabled: boolean
  screen_time_limit_minutes: number
  eye_rest_break_minutes: number
  term_schedule: TermSchedule
  current_term: number
  // Mastery-cycle window — how far back Progress looks when saying whether
  // a term topic moved. travel_mode is what unlocks changing it; see
  // models/schemas.py and utils/masteryCycle.ts for why it is a rolling
  // window rather than a sprint.
  travel_mode: boolean
  mastery_cycle_days: number
  // Comma-separated per area in the form; parsed to string[] on save.
  term_topics: Record<CoreArea, string>
  // Where each interrupted subject left off — see ResumeForm above.
  lesson_resume: ResumeForm[]
  // Not editable here: this is the child's own mute/unmute choice for
  // Bede's narration (PATCH /pod/configs/{name}/voice-narration). Carried
  // through the form only so re-saving the pod doesn't silently reset it.
  voice_narration_enabled: boolean
  // The name the server holds this card under, or null for a card that was
  // never saved. It stays put while the name field is edited, because taking
  // a saved card off this page would not remove the child's records.
  saved_as: string | null
  expandedContext: boolean
  showEnrollment: boolean
}

const blankStudent = (): StudentForm => ({
  student_name: '',
  preferred_name: '',
  name_pronunciation: '',
  reply_depth: 'auto',
  student_reply_choice: true,
  grade: '',
  grade_stage: '3-5',
  sex: '',
  companion_mode: 'full_plan',
  selected_subjects: DEFAULT_SUBJECTS,
  lesson_focus: '',
  faith_emphasis: '',
  current_unit: '',
  faith_tradition: '',
  bible_translation: '',
  curriculum_resources: '',
  character_virtues: '',
  learning_support: '',
  letter_spacing: 'normal' as const,
  line_spacing: 'normal' as const,
  frequent_break_offers: false,
  sprint_minutes: null,
  essay_rhetoric_from_grade: DEFAULT_ESSAY_RHETORIC_FROM_GRADE,
  recitation_passage: '',
  orator_passages: [],
  essay_ready_to_write: false,
  practice_offers: DEFAULT_PRACTICE_OFFERS,
  handwriting_script: DEFAULT_HANDWRITING_SCRIPT,
  save_lesson_conversations: false,
  voice_required: true,
  appearance_locked: false,
  // Derived from DEFAULT_SUBJECTS, not a literal — a new student's session
  // must actually hold the plan they're given. A saved config keeps
  // whatever the parent chose (see formFromConfig's own fallback).
  session_cap_minutes: capForStudyMinutes(studyMinutesFor(DEFAULT_SUBJECTS)),
  screen_time_limit_enabled: false,
  screen_time_limit_minutes: 90,
  eye_rest_break_minutes: 30,
  term_schedule: 'trimester',
  current_term: 1,
  travel_mode: false,
  mastery_cycle_days: DEFAULT_MASTERY_CYCLE_DAYS,
  term_topics: {
    phonics_language: '', mathematics: '', reading_literature: '',
    science: '', writing_composition: '',
  },
  lesson_resume: [],
  voice_narration_enabled: true,
  saved_as: null,
  expandedContext: false,
  showEnrollment: false,
})

// Rebuilds the form from a config already saved on the server, so a parent
// coming back the next day edits their existing plan — and last session's
// resume notes — instead of retyping the pod from a blank page.
const formFromConfig = (c: SessionConfig): StudentForm => {
  const blank = blankStudent()
  return {
    ...blank,
    student_name: c.student_name,
    preferred_name: c.preferred_name ?? '',
    name_pronunciation: c.name_pronunciation ?? '',
    reply_depth: c.reply_depth ?? (c.deeper_replies ? 'deeper' : 'auto'),
    student_reply_choice: c.student_reply_choice ?? true,
    grade: c.grade,
    grade_stage: c.grade_stage,
    sex: c.sex ?? '',
    companion_mode: c.companion_mode ?? 'full_plan',
    selected_subjects: withMandatory(c.subjects),
    recitation_passage: c.recitation_passage ?? '',
    orator_passages: c.orator_passages ?? [],
    lesson_focus: c.lesson_focus ?? '',
    faith_emphasis: c.faith_emphasis ?? '',
    current_unit: c.current_unit ?? '',
    grade8_curriculum: c.grade8_curriculum ?? null,
    upper_curriculum: c.upper_curriculum ?? null,
    faith_tradition: c.faith_tradition ?? '',
    bible_translation: c.bible_translation ?? '',
    curriculum_resources: (c.curriculum_resources ?? []).join(', '),
    character_virtues: (c.character_virtues ?? []).join(', '),
    learning_support: (c.learning_support ?? []).join(', '),
    letter_spacing: c.letter_spacing ?? 'normal',
    line_spacing: c.line_spacing ?? 'normal',
    frequent_break_offers: c.frequent_break_offers ?? false,
    sprint_minutes: cleanSprintMinutes(c.sprint_minutes),
    essay_rhetoric_from_grade: cleanEssayRhetoricGrade(c.essay_rhetoric_from_grade),
    essay_ready_to_write: c.essay_ready_to_write === true,
    practice_offers: c.practice_offers ?? DEFAULT_PRACTICE_OFFERS,
    // Clean, never reject: anything the server would not keep reads as the default.
    handwriting_script: HANDWRITING_SCRIPTS.includes(c.handwriting_script as HandwritingScript)
      ? c.handwriting_script as HandwritingScript : DEFAULT_HANDWRITING_SCRIPT,
    save_lesson_conversations: c.save_lesson_conversations === true,
    voice_required: c.voice_required ?? true,
    appearance_locked: c.appearance_locked ?? false,
    session_cap_minutes: c.session_cap_minutes ?? 120,
    screen_time_limit_enabled: c.screen_time_limit_minutes != null,
    screen_time_limit_minutes: c.screen_time_limit_minutes ?? 90,
    eye_rest_break_minutes: c.eye_rest_break_minutes ?? 30,
    term_schedule: c.term_schedule ?? 'trimester',
    current_term: c.current_term ?? 1,
    travel_mode: c.travel_mode ?? false,
    mastery_cycle_days: c.mastery_cycle_days ?? DEFAULT_MASTERY_CYCLE_DAYS,
    term_topics: {
      ...blank.term_topics,
      ...Object.fromEntries(
        CORE_AREAS.map(({ id }) => [id, (c.term_mastery_topics?.[id] ?? []).join(', ')]),
      ),
    },
    lesson_resume: (c.lesson_resume ?? []).map((r) => ({
      subject: r.subject,
      stopped_at: r.stopped_at,
      next_step: r.next_step ?? '',
      sticking_point: r.sticking_point ?? '',
      recorded_on: r.recorded_on ?? '',
    })),
    voice_narration_enabled: c.voice_narration_enabled ?? true,
    saved_as: c.student_name,
    // Already-filled context shouldn't hide behind a collapsed toggle.
    expandedContext: !!(c.lesson_focus || c.faith_emphasis || c.current_unit || c.faith_tradition || c.bible_translation || c.curriculum_resources?.length || c.character_virtues?.length || c.learning_support?.length),
  }
}

/** What the parent can change on a card, to compare with how it was saved. */
const formKey = ({ saved_as: _saved, expandedContext: _open, showEnrollment: _enroll, ...form }: StudentForm): string =>
  JSON.stringify(form)
const BLANK_FORM = formKey(blankStudent())
const formKeysOf = (configs: SessionConfig[]): Record<string, string> =>
  Object.fromEntries(configs.map((c) => [c.student_name, formKey(formFromConfig(c))]))

const withoutVersions = (configs: (SessionConfig & { config_version?: string })[]): SessionConfig[] =>
  configs.map(({ config_version: _version, ...config }) => config)

const HEADER_LINK = 'flex items-center gap-1.5 px-3 py-2 touch:min-h-[44px] text-sm text-navy-700 border border-navy-200 hover:bg-navy-50 rounded-lg transition-colors'

export default function ParentSetup() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const { podStudents, setPodStudents, logout, token } = useSessionStore()
  const [parentName, setParentName] = useParentName(token)

  const [students, setStudents] = useState<StudentForm[]>([blankStudent()])
  const [enrolledProfiles, setEnrolledProfiles] = useState<string[]>([])
  // Names the server already holds a config for. A child's own PIN can only
  // be set for a saved student (the PIN route 404s otherwise).
  const [savedNames, setSavedNames] = useState<string[]>([])
  // Each saved child's card as last loaded or saved: what "changed" means here.
  const [savedForms, setSavedForms] = useState<Record<string, string>>({})
  const [systemStatus, setSystemStatus] = useState<SystemStatus | null>(null)
  const [statusError, setStatusError] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  // The change check (homeschool-api/routers/pod.py): the version of each
  // stored plan as this page last read or saved it, sent back on every save.
  // A save refused because a plan changed elsewhere names those students
  // here and keeps everything typed on screen until the parent reloads.
  const [configVersions, setConfigVersions] = useState<ConfigVersions>({})
  const [changedElsewhere, setChangedElsewhere] = useState<string[] | null>(null)
  const [reloading, setReloading] = useState(false)
  const [hitlConsent, setHitlConsent] = useState(false)
  // Household consent comes from the server on every load (never stored in
  // the browser). One tick covers every student on this page.
  const { consent, refetch: refetchConsent } = useHouseholdConsent(token)
  // Bind the acknowledgement to the exact notice and proposed student roster.
  // Editing a name or adding a child automatically invalidates the old tick.
  const [consentTickScope, setConsentTickScope] = useState<string | null>(null)
  const consentScope = JSON.stringify([consent?.notice_hash ?? null, students.map((s) => s.student_name.trim())])
  const consentTick = consentTickScope !== null && consentTickScope === consentScope
  const [feedbackEnabled, setFeedbackEnabled] = useState(false)
  // Set only when this save was this family's very first-ever pod (see
  // handleSavePod) — holds the saved configs so BetaIntakeModal's onDone can
  // finish the same navigation handleSavePod would have done immediately,
  // once the one-time intake prompt is skipped or submitted.
  const [pendingFirstSaveConfigs, setPendingFirstSaveConfigs] = useState<SessionConfig[] | null>(null)

  useEffect(() => {
    if (!token) return
    listVoiceProfiles(token).then(setEnrolledProfiles).catch(() => {})
    fetchSystemStatus(token)
      .then(setSystemStatus)
      .catch(() => setStatusError(true))
    isFeedbackEnabled().then(setFeedbackEnabled)
    // Load the pod the parent already saved, so this page opens on their
    // existing plan (resume notes included) rather than a blank form. The
    // functional update is the guard against clobbering anything typed
    // while the request was in flight; failure just leaves the blank form.
    listPodConfigs(token)
      .then((configs) => {
        setSavedNames(configs.map((c) => c.student_name))
        setSavedForms(formKeysOf(configs))
        setConfigVersions(configVersionsOf(configs))
        // Fills the Pod and Progress pages without a save. Skipped if the
        // parent signed out (or in again) while the request was in flight.
        if (useSessionStore.getState().token === token) {
          setPodStudents(withoutVersions(configs))
        }
        if (!configs.length) return
        setStudents((prev) =>
          prev.length === 1 && !prev[0].student_name.trim() && !prev[0].grade.trim()
            ? configs.map(formFromConfig)
            : prev,
        )
      })
      .catch(() => {})
  }, [token, setPodStudents])

  // While the model is not answering (or the first check is still running),
  // ask again every 30 s so the strip turns green on its own once Ollama is
  // back, with no reload. One timer at a time; none once the model is ready.
  // A failed ask re-arms the timer too (recheckTick), so a blip during an
  // outage cannot stop the rechecks for good.
  const [recheckTick, setRecheckTick] = useState(0)
  useEffect(() => {
    const state = systemStatus?.model?.state
    if (!token || (state !== 'not_ready' && state !== 'fallback' && state !== 'checking')) return
    const id = window.setTimeout(() => {
      fetchSystemStatus(token).then(setSystemStatus).catch(() => setRecheckTick((n) => n + 1))
    }, 30_000)
    return () => window.clearTimeout(id)
  }, [token, systemStatus, recheckTick])

  const isEnrolled = (name: string) =>
    enrolledProfiles.some((p) => p.toLowerCase() === name.toLowerCase())

  const update = (i: number, patch: Partial<StudentForm>) =>
    setStudents((prev) => prev.map((s, idx) => (idx === i ? { ...s, ...patch } : s)))

  const toggleSubject = (i: number, id: Subject) => {
    if (MANDATORY_SUBJECTS.includes(id)) return
    // From the latest plan, not the one last drawn: clicks can arrive before
    // the page redraws, and each must add to the others, not replace them.
    setStudents((prev) => prev.map((s, idx) => idx !== i ? s : {
      ...s,
      selected_subjects: s.selected_subjects.includes(id)
        ? s.selected_subjects.filter((x) => x !== id)
        : [...s.selected_subjects, id],
    }))
  }

  const addStudent = () => setStudents((prev) => [...prev, blankStudent()])
  const removeStudent = (i: number) =>
    setStudents((prev) => prev.filter((_, idx) => idx !== i))

  // Every locale this deployment currently supports (Spanish, Italian,
  // Polish) is a grammatically gendered language, so a non-English locale
  // means Bede needs to know each student's sex to address them correctly
  // — see docs/LOCALIZATION.md. An English-only deployment never asks.
  const requireSex = !!systemStatus?.locale && systemStatus.locale !== 'en'

  const isChanged = (s: StudentForm) => formKey(s) !== (s.saved_as ? savedForms[s.saved_as] : BLANK_FORM)
  const leaveTo = (to: string, state?: { deleteStudent: string | null }) => {
    if (students.some(isChanged) && !window.confirm(t('parentSetup.unsavedChanges'))) return
    navigate(to, { state })
  }

  // The server refuses a whole save that includes a child whose collection is
  // paused, or whose consent was withdrawn. So a paused child is never sent,
  // and a withdrawn one only when the parent changed that card (or it is the
  // only one left) and agrees to the notice again. Nobody is resumed here.
  const statusOf = (s: StudentForm) => consent?.students.find((c) => c.student_name === s.student_name.trim())
  const notPaused = students.filter((s) => !statusOf(s)?.paused)
  const wanted = notPaused.filter((s) => !statusOf(s)?.withdrawn || isChanged(s))
  const toSave = wanted.length > 0 ? wanted : notPaused
  const leftOut = new Set(students.filter((s) => !toSave.includes(s)).map((s) => s.student_name.trim()))
  const namesOf = (list: StudentForm[]) => list.map((s) => s.student_name.trim()).join(', ')
  // A child left out of the save does not make the parent agree again to
  // save the others.
  const askedAbout = consent?.students.filter((c) => !leftOut.has(c.student_name)) ?? []
  const consentForSave = consent && leftOut.size > 0
    ? { ...consent, students: askedAbout, needs_consent: askedAbout.some((c) => !c.consented || c.stale) }
    : consent

  // Household status covers saved students only; a new child (or the first
  // child) needs an explicit notice acknowledgement unless install-covered.
  const consentOutstanding = !!consent && tickRequiredToSave(consentForSave, toSave.map((s) => s.student_name))
  const canSave =
    hitlConsent &&
    !!consent &&
    (!consentOutstanding || consentTick) &&
    students.length > 0 &&
    toSave.every((s) =>
      s.student_name.trim() && s.grade.trim() && s.selected_subjects.length > 0 &&
      (!requireSex || s.sex)
    )

  const handleSavePod = async () => {
    if (!canSave || !token) return
    if (toSave.length === 0) {
      setSaveError(t('parentSetup.onlyPaused', { names: namesOf(students) }))
      return
    }
    const pausedEdits = students.filter((s) => statusOf(s)?.paused && isChanged(s))
    setSaving(true)
    setSaveError('')
    const configs: SessionConfig[] = toSave.map((s) => ({
      student_name: s.student_name.trim(),
      preferred_name: s.preferred_name.trim() || undefined,
      name_pronunciation: s.name_pronunciation.trim() || undefined,
      reply_depth: s.reply_depth,
      deeper_replies: s.reply_depth === 'deeper',
      student_reply_choice: s.student_reply_choice,
      grade: s.grade.trim(),
      grade_stage: s.grade_stage,
      sex: s.sex || undefined,
      subjects: withMandatory(s.selected_subjects),
      recitation_passage: s.recitation_passage || null,
      // The server cleans these (and drops an empty one); a passage with no
      // words is left out here too, so a half-added row is not sent.
      orator_passages: s.orator_passages.filter((p) => p.text.trim()),
      lesson_focus: s.lesson_focus.trim() || undefined,
      faith_emphasis: s.faith_emphasis.trim() || undefined,
      current_unit: s.current_unit.trim() || undefined,
      grade8_curriculum: s.grade.trim() === '8' ? s.grade8_curriculum ?? null : null,
      upper_curriculum: UPPER_GRADES.includes(s.grade.trim()) ? s.upper_curriculum ?? null : null,
      faith_tradition: s.faith_tradition.trim() || undefined,
      bible_translation: s.bible_translation.trim() || undefined,
      curriculum_resources: s.curriculum_resources.split(',').map((r) => r.trim()).filter(Boolean).slice(0, 6),
      character_virtues: s.character_virtues.split(',').map((r) => r.trim()).filter(Boolean).slice(0, 12),
      // 10, matching models/schemas.py's _validate_learning_support. This
      // read 8 after the backend cap rose, so the extra two a parent could
      // now enter were dropped HERE, before the request — the backend was
      // raised and nothing could reach it.
      learning_support: s.learning_support.split(',').map((r) => r.trim()).filter(Boolean).slice(0, 10),
      letter_spacing: s.letter_spacing,
      line_spacing: s.line_spacing,
      frequent_break_offers: s.frequent_break_offers,
      sprint_minutes: s.sprint_minutes,
      ...(isEssayStudioGrade(s.grade) ? { essay_rhetoric_from_grade: s.essay_rhetoric_from_grade } : {}),
      ...(isEssayGrammarGrade(s.grade) && s.essay_ready_to_write ? { essay_ready_to_write: true } : {}),
      practice_offers: s.practice_offers,
      handwriting_script: s.handwriting_script,
      save_lesson_conversations: s.save_lesson_conversations,
      voice_required: s.voice_required,
      appearance_locked: s.appearance_locked,
      companion_mode: s.companion_mode,
      session_cap_minutes: Math.max(30, Math.min(240, s.session_cap_minutes)),
      screen_time_limit_minutes: s.screen_time_limit_enabled ? s.screen_time_limit_minutes : null,
      eye_rest_break_minutes: Math.max(30, s.eye_rest_break_minutes),
      term_schedule: s.term_schedule,
      current_term: Math.min(s.current_term, s.term_schedule === 'trimester' ? 3 : 4),
      travel_mode: s.travel_mode,
      // The backend validator is the authority here (it forces the default
      // back when travel mode is off, and clamps to 3-6 weeks when it is on);
      // sending the form value unmodified keeps one source of truth.
      mastery_cycle_days: s.mastery_cycle_days,
      term_mastery_topics: Object.fromEntries(
        CORE_AREAS.map(({ id }) => [
          id,
          s.term_topics[id].split(',').map((t) => t.trim()).filter(Boolean).slice(0, 3),
        ]).filter(([, topics]) => (topics as string[]).length > 0),
      ),
      voice_narration_enabled: s.voice_narration_enabled,
      // Only complete rows for a subject this student is actually doing
      // today — a half-filled row is dropped rather than saved as an empty
      // resume note. The backend re-checks both (schemas.py).
      lesson_resume: s.lesson_resume
        .filter((r): r is ResumeForm & { subject: Subject } =>
          !!r.subject && !!r.stopped_at.trim() && s.selected_subjects.includes(r.subject as Subject))
        .map((r): LessonResume => ({
          subject: r.subject,
          stopped_at: r.stopped_at.trim().slice(0, 300),
          next_step: r.next_step.trim().slice(0, 300) || undefined,
          sticking_point: r.sticking_point.trim().slice(0, 300) || undefined,
          recorded_on: r.recorded_on || undefined,
        })),
    }))
    // Capture BEFORE savePodConfigs/setPodStudents below overwrite it — this
    // is the one moment that can tell "first pod this family has ever
    // created" from "adding another student to an existing pod."
    const isFirstEverPod = podStudents.length === 0
    try {
      const saved = await savePodConfigs(
        token, configs, consentOutstanding && consentTick ? consent!.notice_hash : null, configVersions,
      )
      setConfigVersions((prev) => ({ ...prev, ...(saved ?? {}) }))
      setChangedElsewhere(null)
      // A save never deletes a child, so one the server holds that is not on
      // this page stays on the Pod page, where its records can be deleted.
      const inThisSave = new Set(configs.map((c) => c.student_name))
      setPodStudents([...configs, ...podStudents.filter((s) => !inThisSave.has(s.student_name))])
      setSavedNames((prev) => [...new Set([...prev, ...inThisSave])])
      setSavedForms((prev) => ({
        ...prev, ...Object.fromEntries(toSave.map((s, k) => [configs[k].student_name, formKey(s)])),
      }))
      setStudents((prev) => prev.map((s, i) => {
        const k = toSave.indexOf(students[i])
        return k < 0 ? s : { ...s, saved_as: configs[k].student_name }
      }))
      if (pausedEdits.length > 0) {
        // Stay here: those changes exist only on this page.
        setSaveError(t('parentSetup.pausedNotSaved', { names: namesOf(pausedEdits) }))
        return
      }
      if (isFirstEverPod && feedbackEnabled) {
        // Hold off on navigating — BetaIntakeModal's onDone finishes this
        // exact navigation once the one-time prompt is skipped or sent.
        setPendingFirstSaveConfigs(configs)
      } else {
        proceedAfterSave(configs)
      }
    } catch (err) {
      if (err instanceof ConsentNoticeChangedError) {
        // The notice moved on while this page was open: show the current one
        // and ask again rather than saving against text nobody read.
        setConsentTickScope(null)
        await refetchConsent()
        setSaveError(t('consent.noticeChangedRetry'))
      } else if (err instanceof PodConfigChangedError) {
        // Another device or tab saved (or a child changed a setting) after
        // this page loaded. Nothing was written. The form is left exactly as
        // the parent has it; only the Reload button replaces it.
        setChangedElsewhere(err.students)
      } else {
        setSaveError(err instanceof Error ? err.message : t('parentSetup.saveFailed'))
      }
    } finally {
      setSaving(false)
    }
  }

  // The parent chose to drop this page's copy for what is saved now.
  const reloadLatest = async () => {
    if (!token) return
    setReloading(true)
    setSaveError('')
    try {
      const configs = await listPodConfigs(token)
      setStudents(configs.length ? configs.map(formFromConfig) : [blankStudent()])
      setSavedNames(configs.map((c) => c.student_name))
      setSavedForms(formKeysOf(configs))
      setConfigVersions(configVersionsOf(configs))
      if (useSessionStore.getState().token === token) setPodStudents(withoutVersions(configs))
      setChangedElsewhere(null)
    } catch {
      setSaveError(t('parentSetup.reloadFailed'))
    } finally {
      setReloading(false)
    }
  }

  // Single-student shortcut: start session directly
  const proceedAfterSave = (configs: SessionConfig[]) => {
    // students, not configs: a sibling left out of the save is still here.
    if (students.length === 1) {
      void startLesson(configs[0]).then(() => navigate('/session'))
    } else {
      navigate('/pod')
    }
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-parchment-50 via-parchment-50 to-navy-50/40 p-4 md:p-8">
      <div className="max-w-2xl mx-auto">
        {/* Header. pr-14 keeps Log out clear of the floating text-size button
            (TextSizeControl, fixed top-right) whenever the column reaches the
            edge of the screen: a phone, or a laptop at 200% zoom. */}
        <div className="flex flex-wrap justify-between items-center gap-x-4 gap-y-3 mb-8 pr-14">
          <div>
            <div className="flex items-center gap-3">
              <img src="/bede-icon.webp" alt="Bede" className="w-9 h-9 rounded-full object-cover" />
              <h1 className="text-2xl font-display font-bold text-gray-800">{t('parentSetup.title')}</h1>
            </div>
            {parentName && <p className="text-sm font-medium text-gray-700 mt-1">{t('parentGreeting.welcomeBack', { name: parentName })}</p>}
            <p className="text-sm text-gray-500 mt-1">{t('parentSetup.subtitle')}</p>
          </div>
          {savedNames.length > 0 && (
            <div className="flex flex-wrap items-center gap-3 sm:ml-auto">
              <button type="button" onClick={() => leaveTo('/today')} className={HEADER_LINK}>
                <CalendarDays size={14} /> {t('today.open')}
              </button>
              <button type="button" onClick={() => leaveTo('/pod')} className={HEADER_LINK}>
                <Users size={14} /> {t('parentSetup.podDashboard')}
              </button>
              <button type="button" onClick={() => leaveTo('/progress')} className={HEADER_LINK}>
                <BarChart2 size={14} /> {t('podDashboard.viewProgress')}
              </button>
            </div>
          )}
          <button onClick={() => logout()} className="text-xs text-gray-500 hover:text-gray-700 underline touch:min-h-[44px] touch:px-2 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-navy-400 rounded">
            {t('parentSetup.logOut')}
          </button>
        </div>

        <ConsentBanner consent={consent} onChanged={async () => { setConsentTickScope(null); await refetchConsent() }} />

        {/* System status */}
        <div className={`rounded-xl border px-4 py-3 mb-6 flex items-center gap-4 flex-wrap text-xs ${
          statusError
            ? 'border-red-200 bg-red-50 text-red-700'
            : systemStatus && (systemStatus.model?.state === 'not_ready' || systemStatus.model?.state === 'fallback')
            ? 'border-amber-300 bg-amber-50 text-amber-900'
            : systemStatus
            ? 'border-green-200 bg-green-50 text-green-800'
            : 'border-gray-200 bg-gray-50 text-gray-500'
        }`}>
          {statusError ? (
            <span className="flex items-center gap-1.5"><Database size={13} /> {t('parentSetup.cannotReachServer')}</span>
          ) : systemStatus ? (
            <>
              <span className="flex items-center gap-1.5 font-medium"><Database size={13} /> {t('parentSetup.dbConnected')}</span>
              {systemStatus.model?.state === 'not_ready' && (
                <span role="status" className="flex items-center gap-1.5 font-semibold basis-full">
                  <AlertTriangle size={13} />
                  {systemStatus.model.reason === 'model_missing' || systemStatus.model.reason === 'model_not_chosen'
                    ? t('parentSetup.modelMissing')
                    : t('parentSetup.modelNotAnswering')}
                </span>
              )}
              {systemStatus.model?.state === 'fallback' && (
                <span role="status" className="flex items-center gap-1.5 font-semibold basis-full">
                  <AlertTriangle size={13} /> {t('parentSetup.modelFallback')}
                </span>
              )}
              {systemStatus.model?.state === 'checking' && (
                <span className="flex items-center gap-1.5"><Loader2 size={13} className="animate-spin" /> {t('parentSetup.modelChecking')}</span>
              )}
              {systemStatus.model?.state === 'ready' && (
                <span className="flex items-center gap-1.5"><CheckCircle size={13} /> {t('parentSetup.modelReady')}</span>
              )}
              <span className="flex items-center gap-1.5"><Shield size={13} /> {systemStatus.encryption}</span>
              <span className="flex items-center gap-1.5">
                <Users size={13} />
                {systemStatus.voice_profiles_enrolled === 0
                  ? t('parentSetup.noVoicesEnrolled')
                  : t('parentSetup.voicesEnrolled', { count: systemStatus.voice_profiles_enrolled })}
              </span>
              <span className="flex items-center gap-1.5" title={t('parentSetup.usageEstimateTooltip')}>
                <DollarSign size={13} />
                {t('parentSetup.usageEstimate', { cost: systemStatus.usage.estimated_cost_usd.toFixed(2) })}
              </span>
              {systemStatus.license && (
                <span
                  className={`flex items-center gap-1.5 ${
                    systemStatus.license.tier === 'trial' &&
                    systemStatus.license.days_remaining != null &&
                    systemStatus.license.days_remaining <= 7
                      ? 'text-amber-700 font-medium'
                      : ''
                  }`}
                  title={systemStatus.license.unlimited_learners
                    ? t('parentSetup.campusLicenseTooltip', {
                        licensee: systemStatus.license.licensee,
                        location: systemStatus.license.location_id,
                      })
                    : t('parentSetup.licenseTooltip', {
                        licensee: systemStatus.license.licensee,
                        seats: systemStatus.license.seats,
                      })}
                >
                  {systemStatus.license.tier === 'trial' &&
                  systemStatus.license.days_remaining != null &&
                  systemStatus.license.days_remaining <= 7 ? (
                    <AlertTriangle size={13} />
                  ) : (
                    <KeyRound size={13} />
                  )}
                  {systemStatus.license.tier === 'trial'
                    ? systemStatus.license.days_remaining != null && systemStatus.license.days_remaining >= 0
                      ? t('parentSetup.trialDaysLeft', { count: systemStatus.license.days_remaining })
                      : t('parentSetup.trialExpired')
                    : licenseTierLabel(systemStatus.license.tier, t)}
                </span>
              )}
            </>
          ) : (
            <span>{t('parentSetup.checkingStatus')}</span>
          )}
        </div>

        <BackupNotice token={token!} />
        <ParentGreetingSettings token={token!} name={parentName} onChange={setParentName} />
        <ParentSecuritySettings token={token!} />
        <DeviceSettings token={token!} />
        <OpenSessions token={token!} />
        <LicenseSettings token={token!} />
        <AIProviderSettings token={token!} />
        <VoiceStatusNotice token={token!} />
        <PilotOwnerPanel token={token!} />
        <AgenticLoopInsights token={token!} />

        {/* Student cards */}
        <div className="space-y-4">
          {students.map((student, i) => (
            <StudentCard
              key={i}
              index={i}
              student={student}
              total={students.length}
              isEnrolled={isEnrolled(student.student_name.trim())}
              requireSex={requireSex}
              onUpdate={(patch) => update(i, patch)}
              onToggleSubject={(id) => toggleSubject(i, id)}
              onEnrolled={() => listVoiceProfiles(token!).then(setEnrolledProfiles).catch(() => {})}
              onRemove={() => removeStudent(i)}
              onDeleteData={() => leaveTo('/pod', { deleteStudent: student.saved_as })}
              token={token}
              saved={savedNames.includes(student.student_name.trim())}
            />
          ))}
        </div>

        {/* Add student */}
        {students.length < 8 && (
          <button
            onClick={addStudent}
            className="mt-4 w-full py-3 border-2 border-dashed border-navy-300 rounded-xl text-navy-600 hover:border-navy-400 hover:bg-navy-50 transition-colors flex items-center justify-center gap-2 text-sm font-medium"
          >
            <Plus size={16} /> {t('parentSetup.addAnotherStudent')}
          </button>
        )}
        {!!systemStatus?.children_at_once && (
          <p className="mt-2 text-xs text-navy-600" data-testid="children-at-once">
            {t('parentSetup.childrenAtOnce', { count: systemStatus.children_at_once })}
          </p>
        )}

        {/* Parent HITL consent acknowledgment */}
        <label className="mt-6 flex items-start gap-3 min-h-[44px] cursor-pointer group">
          <input
            type="checkbox"
            checked={hitlConsent}
            onChange={(e) => setHitlConsent(e.target.checked)}
            className="mt-0.5 h-5 w-5 accent-navy-600 flex-shrink-0"
          />
          <span className="text-xs text-gray-600 leading-relaxed">
            <Trans i18nKey="parentSetup.hitlConsent" components={{ strong: <strong /> }} />
          </span>
        </label>

        {/* Household consent: one tick covers every student above */}
        {consent && consentOutstanding && (
          <SetupConsentTick
            consent={consent}
            ticked={consentTick}
            onTick={(checked) => setConsentTickScope(checked ? consentScope : null)}
          />
        )}

        {/* Save */}
        {changedElsewhere && (
          <div
            role="alert"
            data-testid="setup-changed-elsewhere"
            className="mt-4 text-sm text-amber-900 bg-amber-50 border border-amber-200 rounded-lg px-3 py-3"
          >
            <p>{t('parentSetup.changedElsewhere', { names: changedElsewhere.join(', ') })}</p>
            <button
              type="button"
              onClick={reloadLatest}
              disabled={reloading}
              className="mt-2 min-h-[44px] px-4 py-2 rounded-lg bg-white border border-amber-300 font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50 inline-flex items-center gap-2"
            >
              {reloading && <Loader2 size={16} className="animate-spin" />}
              {t('parentSetup.reloadLatest')}
            </button>
          </div>
        )}
        {saveError && (
          <p className="mt-4 text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
            {saveError}
          </p>
        )}
        <button
          onClick={handleSavePod}
          disabled={!canSave || saving}
          className="mt-6 w-full py-4 bg-navy-500 text-white rounded-xl font-semibold text-base hover:bg-navy-600 disabled:opacity-40 disabled:cursor-not-allowed transition-colors flex items-center justify-center gap-2"
        >
          {saving ? (
            <><Loader2 size={18} className="animate-spin" /> {t('parentSetup.saving')}</>
          ) : students.length === 1 ? (
            <>{t('parentSetup.beginSession')}</>
          ) : (
            <>{t('parentSetup.openPodDashboard', { count: students.length })}</>
          )}
        </button>
      </div>

      {pendingFirstSaveConfigs && token && (
        <BetaIntakeModal
          token={token}
          onDone={() => {
            const configs = pendingFirstSaveConfigs
            setPendingFirstSaveConfigs(null)
            proceedAfterSave(configs)
          }}
        />
      )}
    </div>
  )
}

interface StudentCardProps {
  index: number
  student: StudentForm
  total: number
  isEnrolled: boolean
  requireSex: boolean
  onUpdate: (patch: Partial<StudentForm>) => void
  onToggleSubject: (id: Subject) => void
  onEnrolled: () => void
  onRemove: () => void
  onDeleteData: () => void
  token: string | null
  saved: boolean
}

function SetupConsentTick({
  consent,
  ticked,
  onTick,
}: {
  consent: import('../services/api').HouseholdConsent
  ticked: boolean
  onTick: (v: boolean) => void
}) {
  const { t } = useTranslation()
  return (
    <div className="mt-6 rounded-xl border border-gold-300 bg-gold-50 px-4 py-3">
      <ConsentNoticeDisclosure consent={consent} />
      <label className="mt-1 flex items-start gap-3 min-h-[44px] cursor-pointer">
        <input
          type="checkbox"
          checked={ticked}
          onChange={(e) => onTick(e.target.checked)}
          className="mt-1 h-5 w-5 flex-shrink-0 accent-navy-500"
        />
        <span className="text-sm text-gray-800">
          {t('consent.checkbox')}
        </span>
      </label>
      {!ticked && <p className="text-xs text-gray-600 mt-1">{t('consent.tickToSave')}</p>}
    </div>
  )
}

function StudentCard({
  index, student, total, isEnrolled, requireSex,
  onUpdate, onToggleSubject, onEnrolled, onRemove, onDeleteData, token, saved,
}: StudentCardProps) {
  const { t } = useTranslation()
  // Both the grid and the minutes total read from this, so a student moved
  // down to K-2 after picking Logic stops showing it AND stops being
  // billed 15 minutes for a subject the backend will drop on save.
  const availableSubjects = subjectsForStage(student.grade_stage).filter(s =>
    !['spanish', 'computing', 'movement_health'].includes(s.id)
      || student.grade8_curriculum || student.upper_curriculum || student.selected_subjects.includes(s.id))
  const totalMin = student.selected_subjects.reduce((acc, s) => {
    const info = availableSubjects.find((x) => x.id === s)
    return acc + (info?.durationMin ?? 0)
  }, 0)
  // Intent vs. capacity, reconciled in front of the parent rather than left
  // for the timer to resolve by hard-stopping mid-subject. `totalMin` is
  // instruction time; the cap is wall-clock and includes the mandatory break
  // each hour, so the two are never directly comparable — see
  // studyMinutesWithinCap in utils/gradeTimer.ts.
  const availableStudyMin = studyMinutesWithinCap(student.session_cap_minutes)
  const overSubscribedBy = Math.max(0, totalMin - availableStudyMin)
  const capNeededForPlan = capForStudyMinutes(totalMin)

  const label = student.student_name.trim() || t('parentSetup.studentFallbackLabel', { n: index + 1 })

  const addResume = () => onUpdate({ lesson_resume: [...student.lesson_resume, blankResume()] })
  const removeResume = (ri: number) =>
    onUpdate({ lesson_resume: student.lesson_resume.filter((_, k) => k !== ri) })
  const updateResume = (ri: number, patch: Partial<ResumeForm>) =>
    onUpdate({
      lesson_resume: student.lesson_resume.map((r, k) => (k === ri ? { ...r, ...patch } : r)),
    })

  return (
    <div className="bg-white rounded-xl border border-navy-100 shadow-sm overflow-hidden">
      {/* Card header */}
      <div className="flex items-center gap-3 px-5 py-4 border-b border-gray-100">
        <div className="w-8 h-8 rounded-full bg-navy-100 flex items-center justify-center text-navy-700 font-semibold text-sm flex-shrink-0">
          {index + 1}
        </div>
        <span className="font-semibold text-gray-800 flex-1 truncate">{label}</span>
        {student.saved_as && (
          // Opens the Pod page's own confirmation, where the records are
          // actually deleted. Nothing happens to the child from this page.
          <button
            type="button"
            onClick={onDeleteData}
            className="flex-shrink-0 touch:min-h-[44px] text-xs text-gray-500 hover:text-red-600 underline transition-colors"
          >
            {t('podDashboard.deleteAllData')}
          </button>
        )}
        {!student.saved_as && total > 1 && (
          <button
            onClick={onRemove}
            className="p-1.5 touch:min-w-[44px] touch:min-h-[44px] flex items-center justify-center text-gray-400 hover:text-red-500 hover:bg-red-50 rounded-lg transition-colors"
            title={t('parentSetup.removeStudent')}
          >
            <Trash2 size={14} />
          </button>
        )}
      </div>

      <div className="p-5 space-y-5">
        {/* Name + grade */}
        <div className="grid grid-cols-2 gap-4">
          <div>
            <label className="label">{t('parentSetup.studentsName')}</label>
            <input
              type="text"
              value={student.student_name}
              onChange={(e) => onUpdate({ student_name: e.target.value })}
              placeholder={t('parentSetup.namePlaceholder')}
              className="input"
            />
            <label className="label mt-3" htmlFor={`preferred-name-${index}`}>{t('parentSetup.preferredName')}</label>
            <input
              id={`preferred-name-${index}`}
              type="text"
              value={student.preferred_name}
              onChange={(e) => onUpdate({ preferred_name: e.target.value })}
              maxLength={50}
              placeholder={t('parentSetup.preferredNamePlaceholder')}
              className="input"
            />
            <p className="text-xs text-gray-500 mt-1">{t('parentSetup.preferredNameHint')}</p>
            <label className="label mt-3" htmlFor={`name-pronunciation-${index}`}>{t('parentSetup.namePronunciation')}</label>
            <input
              id={`name-pronunciation-${index}`}
              type="text"
              value={student.name_pronunciation}
              onChange={(e) => onUpdate({ name_pronunciation: e.target.value })}
              maxLength={60}
              placeholder={t('parentSetup.namePronunciationPlaceholder')}
              className="input"
              autoComplete="off"
              spellCheck={false}
            />
            <p className="text-xs text-gray-500 mt-1">{t('parentSetup.namePronunciationHint')}</p>
            <label className="label mt-3" htmlFor={`reply-depth-${index}`}>{t('parentSetup.replyDepth')}</label>
            <select
              id={`reply-depth-${index}`}
              className="input"
              value={student.reply_depth}
              onChange={(e) => onUpdate({ reply_depth: e.target.value as StudentForm['reply_depth'] })}
            >
              <option value="auto">{t('parentSetup.replyDepthAuto')}</option>
              <option value="quicker">{t('parentSetup.replyDepthQuicker')}</option>
              <option value="deeper">{t('parentSetup.replyDepthDeeper')}</option>
            </select>
            <p className="text-xs text-gray-500 mt-1">{t('parentSetup.replyDepthHint')}</p>
            <label className="flex items-center gap-2 mt-2 text-sm" htmlFor={`student-reply-choice-${index}`}>
              <input
                id={`student-reply-choice-${index}`}
                type="checkbox"
                checked={student.student_reply_choice}
                onChange={(e) => onUpdate({ student_reply_choice: e.target.checked })}
              />
              {t('parentSetup.studentReplyChoice', { name: student.preferred_name.trim() || student.student_name.trim() || t('parentSetup.yourChild', 'your child') })}
            </label>
            <p className="text-xs text-gray-500 mt-1">{t('parentSetup.studentReplyChoiceHint')}</p>
          </div>
          <div>
            <label className="label">{t('parentSetup.grade')}</label>
            <select
              value={student.grade}
              onChange={(e) => {
                const grade = e.target.value
                const stage = stageForGrade(grade)
                // A curriculum week belongs to one grade's release: changing grade clears it.
                const keepGrade8 = grade.trim() === '8' && !!student.grade8_curriculum
                const course = keepGrade8 ? { upper_curriculum: null } : {
                  grade8_curriculum: null,
                  upper_curriculum: null,
                  selected_subjects: student.selected_subjects.filter(s => !['spanish', 'computing', 'movement_health'].includes(s)),
                }
                onUpdate({ ...(stage ? { grade, grade_stage: stage } : { grade }), ...course })
              }}
              aria-label={t('parentSetup.grade')}
              className="input"
            >
              <option value="">{t('parentSetup.gradeChoose')}</option>
              {/* A grade saved earlier as free text stays selectable, so nothing is lost on edit */}
              {student.grade && !(FAMILY_GRADES as readonly string[]).includes(student.grade) && (
                <option value={student.grade}>{student.grade}</option>
              )}
              {FAMILY_GRADES.map((g) => (
                <option key={g} value={g}>
                  {g === 'K' ? t('parentSetup.gradeKindergarten') : t('parentSetup.gradeOption', { grade: g })}
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* This child's own sign-in PIN (core/child_pin.py) */}
        {token && (
          <ChildPinSettings token={token} studentName={student.student_name.trim()} saved={saved} />
        )}

        {/* Grade stage */}
        <div className="grid grid-cols-3 gap-2">
          {GRADE_STAGES.map((s) => (
            <button
              key={s.value}
              onClick={() => onUpdate({ grade_stage: s.value })}
              className={`rounded-xl border-2 p-2.5 text-left transition-all ${
                student.grade_stage === s.value
                  ? 'border-navy-500 bg-navy-50'
                  : 'border-gray-200 bg-white hover:border-navy-200'
              }`}
            >
              <div className="text-lg mb-0.5">{s.emoji}</div>
              <div className="font-semibold text-xs text-gray-800">{s.label}</div>
              <div className="text-xs text-gray-400 leading-tight">{t(s.descriptionKey)}</div>
            </button>
          ))}
        </div>

        {/* Companion mode — a starting point, not a lock; picking one fills
            in subjects + session length below, both still freely editable
            afterward. Meets the family where they are: new to homeschooling
            or easing into AI deliberately, wanting more structure, or ready
            for the full rotation. */}
        <div>
          <label className="label">{t('parentSetup.companionModeLabel')}</label>
          <div className="grid grid-cols-3 gap-2">
            {COMPANION_MODES.map((m) => (
              <button
                key={m.value}
                onClick={() => onUpdate({
                  companion_mode: m.value,
                  selected_subjects: m.subjects,
                  session_cap_minutes: m.sessionCapMinutes,
                })}
                className={`rounded-xl border-2 p-2.5 text-left transition-all ${
                  student.companion_mode === m.value
                    ? 'border-navy-500 bg-navy-50'
                    : 'border-gray-200 bg-white hover:border-navy-200'
                }`}
              >
                <div className="text-lg mb-0.5">{m.emoji}</div>
                <div className="font-semibold text-xs text-gray-800">{t(m.labelKey)}</div>
                <div className="text-xs text-gray-400 leading-tight">{t(m.descriptionKey)}</div>
              </button>
            ))}
          </div>
        </div>

        {/* K-2 practice (docs/K2_PRACTICE.md §4): one tap per child, Off
            included, so a parent can stop Bede offering practice at once. */}
        {student.grade_stage === 'K-2' && (
          <div role="radiogroup" aria-label={t('parentSetup.practiceOffersLabel')} data-testid="practice-offers">
            <span className="label">{t('parentSetup.practiceOffersLabel')}</span>
            <div className="grid grid-cols-3 gap-2">
              {PRACTICE_OFFERS.map((value) => (
                <button
                  key={value}
                  type="button"
                  role="radio"
                  aria-checked={student.practice_offers === value}
                  onClick={() => onUpdate({ practice_offers: value })}
                  className={`rounded-xl border-2 p-2.5 text-left transition-all ${
                    student.practice_offers === value
                      ? 'border-navy-500 bg-navy-50'
                      : 'border-gray-200 bg-white hover:border-navy-200'
                  }`}
                >
                  <div className="font-semibold text-xs text-gray-800">{t(`parentSetup.practiceOffers_${value}`)}</div>
                  <div className="text-xs text-gray-500 leading-tight">{t(`parentSetup.practiceOffers_${value}Help`)}</div>
                </button>
              ))}
            </div>
            <p className="text-xs text-gray-500 mt-1.5">{t('parentSetup.practiceOffersHelp')}</p>
          </div>
        )}

        {/* Letter Time's letter shapes (docs/K2_PRACTICE.md §5.2, decision
            40(c)): the family's own handwriting program, so Bede never shows
            a different form from the one used at home. K-2 only. */}
        {student.grade_stage === 'K-2' && (
          <div role="radiogroup" aria-label={t('parentSetup.handwritingScriptLabel')} data-testid="handwriting-script">
            <span className="label">{t('parentSetup.handwritingScriptLabel')}</span>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              {HANDWRITING_SCRIPTS.map((value) => (
                <button
                  key={value}
                  type="button"
                  role="radio"
                  aria-checked={student.handwriting_script === value}
                  onClick={() => onUpdate({ handwriting_script: value })}
                  className={`rounded-xl border-2 p-2.5 text-left transition-all ${
                    student.handwriting_script === value
                      ? 'border-navy-500 bg-navy-50'
                      : 'border-gray-200 bg-white hover:border-navy-200'
                  }`}
                >
                  <div className="font-semibold text-xs text-gray-800">{t(`parentSetup.handwritingScript_${value}`)}</div>
                  <div className="text-xs text-gray-500 leading-tight">{t(`parentSetup.handwritingScript_${value}Help`)}</div>
                </button>
              ))}
            </div>
            <p className="text-xs text-gray-500 mt-1.5">{t('parentSetup.handwritingScriptHelp')}</p>
          </div>
        )}

        {/* Sex — only asked when the deployment's locale needs it for
            grammatically correct address (Spanish, Italian, Polish so far;
            an English-only deployment never sees this). */}
        {requireSex && (
          <div>
            <label className="label">{t('parentSetup.sex')}</label>
            <div className="grid grid-cols-2 gap-2">
              {(['male', 'female'] as const).map((value) => (
                <button
                  key={value}
                  onClick={() => onUpdate({ sex: value })}
                  className={`rounded-xl border-2 py-2.5 text-sm font-medium transition-all ${
                    student.sex === value
                      ? 'border-navy-500 bg-navy-50 text-navy-800'
                      : 'border-gray-200 bg-white text-gray-600 hover:border-navy-200'
                  }`}
                >
                  {value === 'male' ? t('parentSetup.sexMale') : t('parentSetup.sexFemale')}
                </button>
              ))}
            </div>
            <p className="text-xs text-gray-400 mt-1.5">
              {student.student_name.trim()
                ? t('parentSetup.sexHelpNamed', { name: student.student_name.trim() })
                : t('parentSetup.sexHelpUnnamed')}
            </p>
          </div>
        )}

        {/* Subjects */}
        <Grade8CourseControls grade={student.grade} value={student.grade8_curriculum}
          subjects={student.selected_subjects}
          onChange={grade8_curriculum => onUpdate({
            grade8_curriculum,
            selected_subjects: grade8_curriculum ? student.selected_subjects
              : student.selected_subjects.filter(s => !['spanish', 'computing', 'movement_health'].includes(s)),
          })}
          load={getGrade8Release} />
        <UpperCourseControls grade={student.grade} value={student.upper_curriculum}
          subjects={student.selected_subjects}
          onChange={upper_curriculum => onUpdate({
            upper_curriculum,
            selected_subjects: upper_curriculum ? student.selected_subjects
              : student.selected_subjects.filter(s => !['spanish', 'computing', 'movement_health'].includes(s)),
          })}
          load={getUpperRelease} />
        <div>
          <div className="flex flex-wrap items-center justify-between gap-x-3 mb-2">
            <label className="label mb-0">{student.grade8_curriculum || student.upper_curriculum ? t('parentSetup.curriculumSubjects', 'Curriculum subjects') : t('parentSetup.subjects')}</label>
            <span className={`text-xs ${overSubscribedBy > 0 ? 'text-amber-700 font-medium' : 'text-gray-400'}`}>
              {t('parentSetup.minutesShort', { count: totalMin })} / {t('parentSetup.minutesShort', { count: availableStudyMin })}
            </span>
          </div>
          {overSubscribedBy > 0 && (
            <div className="mb-2 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2">
              <AlertTriangle size={14} className="mt-0.5 flex-shrink-0 text-amber-600" />
              <p className="text-xs text-amber-800">
                {t('parentSetup.subjectsOverCap', {
                  over: overSubscribedBy,
                  cap: student.session_cap_minutes,
                  needed: capNeededForPlan,
                })}
              </p>
            </div>
          )}
          {/* Single column, not a 2-up grid: several labels (Greek & New
              Testament Foundations, Latin & Christian Foundations, Scripture
              & Bible Study) don't fit a half-width card on one line, and
              wrapping to two lines read as unpolished. Full width comfortably
              fits every current label on one line; truncate + title remain
              as a safety net for a future label that doesn't. The left
              border is each subject's own color from SUBJECTS, matching
              agnusdei.ai's curriculum color binder — see that field's own
              comment in types/index.ts. */}
          <div className="grid grid-cols-1 gap-1.5">
            {availableSubjects.map((s) => {
              const required = MANDATORY_SUBJECTS.includes(s.id)
              const active = required || student.selected_subjects.includes(s.id)
              return (
                <button
                  key={s.id}
                  onClick={() => onToggleSubject(s.id)}
                  aria-pressed={active}
                  aria-disabled={required || undefined}
                  title={required ? t('parentSetup.subjectAlwaysIncluded') : undefined}
                  style={{ borderLeftColor: s.color, borderLeftWidth: '4px' }}
                  className={`flex items-center gap-2 rounded-xl border-2 pl-2 pr-3 py-2 touch:min-h-[44px] text-left transition-all hover:scale-[1.02] active:scale-[0.98] min-w-0 ${
                    active ? 'border-navy-400 bg-navy-50 shadow-sm' : 'border-gray-200 bg-white opacity-50'
                  }`}
                >
                  <s.Icon size={16} className="flex-shrink-0 text-current" />
                  <div className="flex-1 min-w-0 flex items-baseline gap-2">
                    <span className="text-xs font-medium text-gray-800 truncate" title={s.label}>{s.label}</span>
                    <span className="text-xs text-gray-400 flex-shrink-0">{t('parentSetup.minutesShort', { count: s.durationMin })}</span>
                  </div>
                  {required && <span className="text-[11px] text-sage-700 flex-shrink-0">{t('parentSetup.subjectAlwaysIncludedShort')}</span>}
                </button>
              )
            })}
          </div>
          {token && (
            <RecitationPassagePicker
              token={token} grade={student.grade} value={student.recitation_passage}
              onChange={(id) => onUpdate({ recitation_passage: id })}
            />
          )}
          {/* Orator's Studio opens in grade 3. */}
          {!['', 'K', '1', '2'].includes(student.grade.trim()) && (
            <OratorPassagesEditor
              value={student.orator_passages}
              onChange={(next) => onUpdate({ orator_passages: next })}
            />
          )}
        </div>

        {/* Voice / accessibility */}
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 p-3 bg-gray-50 rounded-xl">
          <div>
            <p className="text-sm font-medium text-gray-700">{t('parentSetup.voiceVerification')}</p>
            <p className="text-xs text-gray-500 mt-0.5">
              {student.voice_required
                ? t('parentSetup.voiceVerificationOn')
                : t('parentSetup.voiceVerificationOff')}
            </p>
          </div>
          <button
            onClick={() => onUpdate({ voice_required: !student.voice_required })}
            className={`relative w-11 h-6 rounded-full transition-colors flex-shrink-0 ${
              student.voice_required ? 'bg-navy-500' : 'bg-gray-300'
            }`}
          >
            <span
              className={`absolute top-0.5 left-0.5 w-5 h-5 bg-white rounded-full shadow transition-transform ${
                student.voice_required ? 'translate-x-5' : 'translate-x-0'
              }`}
            />
          </button>
        </div>

        {/* Appearance lock — hides the chat theme/bubble picker in this
            student's sessions. For children who find open-ended
            customization a distraction magnet, choice happens here with
            the parent, not mid-lesson. */}
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 p-3 bg-gray-50 rounded-xl">
          <div>
            <p className="text-sm font-medium text-gray-700">{t('parentSetup.lockChatAppearance')}</p>
            <p className="text-xs text-gray-500 mt-0.5">
              {student.appearance_locked
                ? t('parentSetup.appearanceLockedOn')
                : t('parentSetup.appearanceLockedOff')}
            </p>
          </div>
          <button
            onClick={() => onUpdate({ appearance_locked: !student.appearance_locked })}
            className={`relative w-11 h-6 rounded-full transition-colors flex-shrink-0 ${
              student.appearance_locked ? 'bg-navy-500' : 'bg-gray-300'
            }`}
          >
            <span
              className={`absolute top-0.5 left-0.5 w-5 h-5 bg-white rounded-full shadow transition-transform ${
                student.appearance_locked ? 'translate-x-5' : 'translate-x-0'
              }`}
            />
          </button>
        </div>

        {/* Session hard stop — on by default and there by design; the
            parent (already behind the parent password to be on this page)
            may extend it, but never beyond 4 hours, and every hour of
            session time still gets its mandatory 10-minute break. */}
        <div className="p-3 bg-gray-50 rounded-xl">
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
            <div>
              <p className="text-sm font-medium text-gray-700">{t('parentSetup.sessionLength')}</p>
              <p className="text-xs text-gray-500 mt-0.5">
                {t('parentSetup.sessionLengthHelp')}
              </p>
            </div>
            <div className="w-24 flex-shrink-0">
              <input
                type="number"
                min={30}
                max={240}
                step={15}
                value={student.session_cap_minutes}
                onChange={(e) =>
                  onUpdate({ session_cap_minutes: Math.max(30, Math.min(240, Number(e.target.value) || 120)) })
                }
                className="input"
              />
              <p className="text-xs text-gray-400 mt-1 text-center">{t('parentSetup.minutes')}</p>
            </div>
          </div>
        </div>

        {/* Screen time limit + eye-rest break */}
        <div className="p-3 bg-gray-50 rounded-xl space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
            <div>
              <p className="text-sm font-medium text-gray-700">{t('parentSetup.limitScreenTime')}</p>
              <p className="text-xs text-gray-500 mt-0.5">
                {student.screen_time_limit_enabled
                  ? t('parentSetup.screenTimeOn', { minutes: student.screen_time_limit_minutes })
                  : t('parentSetup.screenTimeOff')}
              </p>
            </div>
            <button
              onClick={() => onUpdate({ screen_time_limit_enabled: !student.screen_time_limit_enabled })}
              className={`relative w-11 h-6 rounded-full transition-colors flex-shrink-0 ${
                student.screen_time_limit_enabled ? 'bg-navy-500' : 'bg-gray-300'
              }`}
            >
              <span
                className={`absolute top-0.5 left-0.5 w-5 h-5 bg-white rounded-full shadow transition-transform ${
                  student.screen_time_limit_enabled ? 'translate-x-5' : 'translate-x-0'
                }`}
              />
            </button>
          </div>

          {student.screen_time_limit_enabled && (
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="label">{t('parentSetup.screenTimeCapLabel')}</label>
                <input
                  type="number"
                  min={15}
                  max={480}
                  step={5}
                  value={student.screen_time_limit_minutes}
                  onChange={(e) =>
                    onUpdate({ screen_time_limit_minutes: Math.max(15, Math.min(480, Number(e.target.value) || 15)) })
                  }
                  className="input"
                />
              </div>
              <div>
                <label className="label">{t('parentSetup.eyeRestBreakLabel')}</label>
                <input
                  type="number"
                  min={30}
                  max={120}
                  step={5}
                  value={student.eye_rest_break_minutes}
                  onChange={(e) =>
                    onUpdate({ eye_rest_break_minutes: Math.max(30, Math.min(120, Number(e.target.value) || 30)) })
                  }
                  className="input"
                />
                <p className="text-xs text-gray-400 mt-1">{t('parentSetup.eyeRestMinimum')}</p>
              </div>
            </div>
          )}
        </div>

        {/* Voice enrollment */}
        {student.student_name.trim() && student.voice_required && (
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
            <p className="text-sm text-gray-600">
              {isEnrolled
                ? <><CheckCircle size={13} className="inline text-navy-500 mr-1" />{t('parentSetup.voiceEnrolled')}</>
                : t('parentSetup.noVoiceProfile')}
            </p>
            <button
              onClick={() => onUpdate({ showEnrollment: true })}
              className="flex items-center gap-1.5 px-3 py-1.5 touch:min-h-[44px] rounded-lg border-2 border-navy-300 text-navy-700 hover:bg-navy-50 text-xs font-medium transition-colors"
            >
              <Mic size={12} />
              {isEnrolled ? t('parentSetup.reEnrol') : t('parentSetup.enrolVoice')}
            </button>
          </div>
        )}

        {/* Term & mastery outcomes */}
        <div className="p-3 bg-gray-50 rounded-xl space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-sm font-medium text-gray-700">{t('parentSetup.termMasteryOutcomes')}</p>
              <p className="text-xs text-gray-500 mt-0.5">
                {student.term_schedule === 'trimester'
                  ? t('parentSetup.trimesterYear')
                  : t('parentSetup.quarterYear')} · {t('parentSetup.termMasterySuffix')}
              </p>
              {/* current_term (with the grade) also drives Art & Music's
                  one-artist-per-term picture study (services/ai_service.py's
                  _TERM_ARTISTS / _term_rotation_index) — nothing else in the
                  UI says so. The picture within a term now changes weekly on
                  its own; the ARTIST still only moves when this does, so a
                  parent who never advances it stays with one artist for
                  months without knowing why. */}
              <p className="text-xs text-gray-400 mt-0.5">{t('parentSetup.termAdvanceHint')}</p>
            </div>
            <div className="flex flex-wrap items-center gap-2 min-w-0">
              <select
                value={student.term_schedule}
                onChange={(e) => {
                  const term_schedule = e.target.value as TermSchedule
                  onUpdate({
                    term_schedule,
                    current_term: Math.min(student.current_term, term_schedule === 'trimester' ? 3 : 4),
                  })
                }}
                className="input !w-auto text-xs py-1.5"
              >
                <option value="trimester">{t('parentSetup.termsOption')}</option>
                <option value="quarterly">{t('parentSetup.quartersOption')}</option>
              </select>
              <select
                value={student.current_term}
                onChange={(e) => onUpdate({ current_term: Number(e.target.value) })}
                className="input !w-auto text-xs py-1.5"
              >
                {Array.from({ length: student.term_schedule === 'trimester' ? 3 : 4 }, (_, i) => i + 1).map((n) => (
                  <option key={n} value={n}>
                    {student.term_schedule === 'trimester' ? t('parentSetup.termN', { n }) : t('parentSetup.quarterN', { n })}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <div className="space-y-2">
            {CORE_AREAS.map(({ id, label }) => (
              <div key={id}>
                <label className="label text-xs">{label}</label>
                <input
                  type="text"
                  value={student.term_topics[id]}
                  onChange={(e) => onUpdate({ term_topics: { ...student.term_topics, [id]: e.target.value } })}
                  placeholder={t('parentSetup.termTopicsPlaceholder')}
                  className="input text-xs"
                />
              </div>
            ))}
            <p className="text-xs text-gray-400">
              {t('parentSetup.termTopicsHelp')}
            </p>
          </div>

          {/* Travel mode — the ONLY control over the mastery-cycle window.
              With it off there is exactly one honest window (28 actual
              days, what the guarantee is written against), so a family that
              doesn't travel is never asked to pick a number. Turning it on
              is the parent saying "our weeks aren't regular", and the
              choice appears then and only then. This changes nothing about
              how the child is taught — it widens how far back Progress
              looks so the same evidence has room to accumulate. */}
          <div className="pt-3 border-t border-gray-200">
            <label className="flex items-start gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={student.travel_mode}
                onChange={(e) => onUpdate({
                  travel_mode: e.target.checked,
                  // Coming home resets the window, so a parent never has to
                  // remember what it used to be. Mirrors the backend
                  // validator, which does the same thing authoritatively.
                  mastery_cycle_days: e.target.checked ? student.mastery_cycle_days : DEFAULT_MASTERY_CYCLE_DAYS,
                })}
                className="mt-0.5"
              />
              <span className="min-w-0">
                <span className="text-sm font-medium text-gray-700">{t('parentSetup.travelMode')}</span>
                <span className="block text-xs text-gray-500 mt-0.5">{t('parentSetup.travelModeHelp')}</span>
              </span>
            </label>
            {student.travel_mode && (
              <div className="mt-2 flex items-center gap-2 pl-6">
                <label htmlFor={`cycle-${student.student_name}`} className="text-xs text-gray-600">
                  {t('parentSetup.masteryWindowLabel')}
                </label>
                <select
                  id={`cycle-${student.student_name}`}
                  value={student.mastery_cycle_days}
                  onChange={(e) => onUpdate({ mastery_cycle_days: Number(e.target.value) })}
                  className="input !w-auto text-xs py-1.5"
                >
                  {[21, 28, 35, 42].map((d) => (
                    <option key={d} value={d}>{t('parentSetup.weeksN', { n: d / 7 })}</option>
                  ))}
                </select>
              </div>
            )}
          </div>
        </div>

        {/* Pick up where we left off — the parent tells Bede where an
            interrupted lesson stopped, so the subject resumes mid-thread
            instead of opening as though it were new. A note can only ever
            attach to a subject chosen above; there's no free-text topic
            field, by design. */}
        <div className="p-3 bg-gray-50 rounded-xl space-y-3">
          <div>
            <p className="text-sm font-medium text-gray-700 flex items-center gap-1.5">
              <BookMarked size={14} className="text-navy-500" /> {t('parentSetup.resumeTitle')}
            </p>
            <p className="text-xs text-gray-500 mt-0.5">{t('parentSetup.resumeHelp')}</p>
          </div>

          {student.lesson_resume.map((entry, ri) => {
            const takenElsewhere = student.lesson_resume
              .filter((_, k) => k !== ri)
              .map((r) => r.subject)
            // The row's own subject stays in the list even if it was later
            // deselected above, so the parent can see what it points at
            // rather than the select silently blanking.
            const options = [
              ...student.selected_subjects.filter((s) => !takenElsewhere.includes(s)),
              ...(entry.subject && !student.selected_subjects.includes(entry.subject)
                ? [entry.subject]
                : []),
            ]
            const notScheduled = !!entry.subject && !student.selected_subjects.includes(entry.subject)
            return (
              <div key={ri} className="bg-white border border-gray-200 rounded-xl p-3 space-y-2">
                <div className="flex items-center gap-2">
                  <select
                    value={entry.subject}
                    onChange={(e) => updateResume(ri, { subject: e.target.value as Subject | '' })}
                    className="input !w-auto flex-1 text-xs py-1.5"
                  >
                    <option value="">{t('parentSetup.resumeChooseSubject')}</option>
                    {options.map((s) => (
                      <option key={s} value={s}>{SUBJECT_MAP[s].label}</option>
                    ))}
                  </select>
                  <input
                    type="date"
                    value={entry.recorded_on}
                    onChange={(e) => updateResume(ri, { recorded_on: e.target.value })}
                    title={t('parentSetup.resumeDate')}
                    className="input !w-auto text-xs py-1.5"
                  />
                  <button
                    onClick={() => removeResume(ri)}
                    title={t('parentSetup.resumeRemove')}
                    className="p-1.5 text-gray-400 hover:text-red-500 hover:bg-red-50 rounded-lg transition-colors flex-shrink-0"
                  >
                    <X size={14} />
                  </button>
                </div>

                {notScheduled && (
                  <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-2 py-1.5">
                    {t('parentSetup.resumeSubjectNotScheduled')}
                  </p>
                )}

                <div>
                  <label className="label text-xs">{t('parentSetup.resumeStoppedAt')}</label>
                  <textarea
                    value={entry.stopped_at}
                    onChange={(e) => updateResume(ri, { stopped_at: e.target.value })}
                    placeholder={t('parentSetup.resumeStoppedAtPlaceholder')}
                    rows={2}
                    maxLength={300}
                    className="input text-xs resize-none"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="label text-xs">{t('parentSetup.resumeNextStep')}</label>
                    <input
                      type="text"
                      value={entry.next_step}
                      onChange={(e) => updateResume(ri, { next_step: e.target.value })}
                      placeholder={t('parentSetup.resumeNextStepPlaceholder')}
                      maxLength={300}
                      className="input text-xs"
                    />
                  </div>
                  <div>
                    <label className="label text-xs">{t('parentSetup.resumeStickingPoint')}</label>
                    <input
                      type="text"
                      value={entry.sticking_point}
                      onChange={(e) => updateResume(ri, { sticking_point: e.target.value })}
                      placeholder={t('parentSetup.resumeStickingPointPlaceholder')}
                      maxLength={300}
                      className="input text-xs"
                    />
                  </div>
                </div>
              </div>
            )
          })}

          {student.lesson_resume.length < student.selected_subjects.length && (
            <button
              onClick={addResume}
              className="flex items-center gap-1.5 touch:min-h-[44px] text-xs font-medium text-navy-600 hover:text-navy-800"
            >
              <Plus size={13} /> {t('parentSetup.resumeAdd')}
            </button>
          )}
          <p className="text-xs text-gray-400">{t('parentSetup.resumeOnlyChosenSubjects')}</p>
        </div>

        {/* Optional context — collapsed by default */}
        <div>
          <button
            onClick={() => onUpdate({ expandedContext: !student.expandedContext })}
            className="flex items-center gap-1.5 touch:min-h-[44px] text-xs text-gray-500 hover:text-gray-700"
          >
            {student.expandedContext ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            {t('parentSetup.sessionContextOptional')}
          </button>
          {student.expandedContext && (
            <div className="mt-3 space-y-3">
              <div>
                <label className="label">{t('parentSetup.currentUnit')}</label>
                <input
                  type="text"
                  value={student.current_unit}
                  onChange={(e) => onUpdate({ current_unit: e.target.value })}
                  placeholder={t('parentSetup.currentUnitPlaceholder')}
                  className="input"
                />
              </div>
              <div>
                <label className="label">{t('parentSetup.faithFocus')}</label>
                <input
                  type="text"
                  value={student.faith_emphasis}
                  onChange={(e) => onUpdate({ faith_emphasis: e.target.value })}
                  placeholder={t('parentSetup.faithFocusPlaceholder')}
                  className="input"
                />
              </div>
              {(student.selected_subjects.includes('scripture') || student.selected_subjects.includes('saints')) && (
                <div>
                  <label className="label" htmlFor={`faith-tradition-${index}`}>{t('parentSetup.faithTradition')}</label>
                  <FaithTraditionSelect
                    id={`faith-tradition-${index}`}
                    value={student.faith_tradition}
                    onChange={(v) => onUpdate({ faith_tradition: v })}
                    className="input"
                  />
                  <p className="text-xs text-gray-400 mt-1">{t('parentSetup.faithTraditionHint')}</p>
                </div>
              )}
              {/* Latin is included here but deliberately NOT in the church-tradition
                  gate above: the subject quotes Scripture in English alongside its
                  Vulgate text, so the translation preference applies — but its content
                  is the shared Christian inheritance by design, so it never needs a
                  denominational label to teach. See services/latin_catalog.py. */}
              {(student.selected_subjects.includes('scripture') || student.selected_subjects.includes('saints')
                || student.selected_subjects.includes('morning_time')
                || student.selected_subjects.includes('latin')
                || student.selected_subjects.includes('greek')) && (
                <div>
                  <label className="label">{t('parentSetup.bibleTranslation')}</label>
                  <select
                    value={student.bible_translation}
                    onChange={(e) => onUpdate({ bible_translation: e.target.value })}
                    className="input bg-white cursor-pointer"
                  >
                    <option value="">{t('parentSetup.bibleTranslationDefault')}</option>
                    {BIBLE_TRANSLATIONS.map((v) => (
                      <option key={v} value={v}>{v}</option>
                    ))}
                  </select>
                  <p className="text-xs text-gray-400 mt-1">{t('parentSetup.bibleTranslationHint')}</p>
                </div>
              )}
              {/* What helps this child. Placed directly above the
                  curriculum-resources field because they are the same kind of
                  thing — context a parent supplies about how the day should
                  run — and deliberately NOT near anything that looks like an
                  assessment. Bede never infers this and never names a reason
                  for it; see the backend's _learning_support_note. */}
              <div>
                <label className="label">{t('parentSetup.learningSupport')}</label>
                <input
                  type="text"
                  value={student.learning_support}
                  onChange={(e) => onUpdate({ learning_support: e.target.value })}
                  placeholder={t('parentSetup.learningSupportPlaceholder')}
                  className="input"
                />
                <div className="flex flex-wrap gap-1.5 mt-1.5">
                  {LEARNING_SUPPORT_SUGGESTIONS.map((name) => {
                    const already = student.learning_support
                      .split(',').map((r) => r.trim().toLowerCase()).includes(name.toLowerCase())
                    return (
                      <button
                        key={name}
                        type="button"
                        disabled={already}
                        onClick={() => onUpdate({
                          learning_support: [student.learning_support, name].filter(Boolean).join(', '),
                        })}
                        className={`text-xs px-2 py-1 touch:min-h-[44px] touch:px-3 rounded-full border ${
                          already
                            ? 'bg-sage-50 border-sage-200 text-sage-500 cursor-default'
                            : 'bg-white border-sage-200 text-sage-700 hover:bg-sage-50 cursor-pointer'
                        }`}
                      >
                        {already ? `✓ ${name}` : `+ ${name}`}
                      </button>
                    )
                  })}
                </div>
                <p className="text-xs text-gray-400 mt-1">{t('parentSetup.learningSupportHint')}</p>
              </div>

              {/* Reading presentation — the half learning_support cannot reach.
                  That field changes what Bede SAYS; these change what the
                  screen LOOKS LIKE, which for a child whose obstacle is
                  decoding the text is most of the accommodation. Deliberately
                  not a "dyslexia mode": a setting named after a condition
                  makes this software hold a diagnosis, which the whole
                  learning-support design refuses, and would fit two children
                  with the same diagnosis equally badly.

                  Explanation lives in the TOOLTIP and in the docs, never as
                  body text here. A settings panel is a place to change a
                  setting; the reasoning belongs in docs/SPECIAL_NEEDS.md and
                  docs/ACCESSIBILITY_RESEARCH.md, which is where a parent
                  deciding what to turn on is actually reading. `title` sits
                  on the wrapping <label> rather than on each <select>, since
                  a tooltip is inherited from an ancestor and two copies of
                  one string is one more place to drift.

                  Note the real cost, since it is not nothing: `title` needs
                  hover, which a tablet has not got (IconButton.tsx's own
                  comment records the same limitation), so on a touch device
                  the docs are the only route to the reasoning. That is the
                  accepted trade — this panel is reached from a parent's
                  setup screen, not mid-lesson on a child's tablet.

                  TEXT SIZE IS NOT HERE, and its absence is the decision.
                  `TextSizeControl` (mounted from AppShell, on every screen)
                  already offers it and scales the ROOT font size, so it
                  reaches the whole product rather than the few elements a
                  setting here could. A duplicate shipped in #486 without
                  checking for it and was removed. See decision register
                  entry 24, docs/ACCESSIBILITY_RESEARCH.md and
                  docs/SPECIAL_NEEDS.md. */}
              <div>
                <label className="label" title={t('parentSetup.readingPresentationTooltip')}>
                  {t('parentSetup.readingPresentation')}
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 mt-1">
                  <div>
                    <label className="block" title={t('parentSetup.letterSpacingTooltip')}>
                      <span className="block text-xs text-gray-500 mb-1">{t('parentSetup.letterSpacing')}</span>
                      <select
                        value={student.letter_spacing}
                        onChange={(e) => onUpdate({ letter_spacing: e.target.value as StudentForm['letter_spacing'] })}
                        className="input"
                      >
                        <option value="normal">{t('parentSetup.spacingNormal')}</option>
                        <option value="wide">{t('parentSetup.spacingWide')}</option>
                        <option value="wider">{t('parentSetup.spacingWider')}</option>
                      </select>
                    </label>
                  </div>
                  <div>
                    <label className="block" title={t('parentSetup.lineSpacingTooltip')}>
                      <span className="block text-xs text-gray-500 mb-1">{t('parentSetup.lineSpacing')}</span>
                      <select
                        value={student.line_spacing}
                        onChange={(e) => onUpdate({ line_spacing: e.target.value as StudentForm['line_spacing'] })}
                        className="input"
                      >
                        <option value="normal">{t('parentSetup.spacingNormal')}</option>
                        <option value="relaxed">{t('parentSetup.lineRelaxed')}</option>
                        <option value="loose">{t('parentSetup.lineLoose')}</option>
                      </select>
                    </label>
                  </div>
                </div>

                <label
                  className="flex items-start gap-2 mt-3 cursor-pointer"
                  title={t('parentSetup.frequentBreaksTooltip')}
                >
                  <input
                    type="checkbox"
                    checked={student.frequent_break_offers}
                    onChange={(e) => onUpdate({ frequent_break_offers: e.target.checked })}
                    className="mt-0.5"
                  />
                  <span className="text-sm text-gray-700">{t('parentSetup.frequentBreaks')}</span>
                </label>

                <label className="block mt-3">
                  <span className="text-sm text-gray-700">{t('parentSetup.sprintLength')}</span>
                  <select
                    value={student.sprint_minutes ?? ''}
                    onChange={(e) => onUpdate({
                      sprint_minutes: cleanSprintMinutes(Number(e.target.value)),
                    })}
                    className="input mt-1"
                  >
                    <option value="">{t('parentSetup.sprintUsual')}</option>
                    {SPRINT_MINUTES_OPTIONS.map((m) => (
                      <option key={m} value={m}>{t(`parentSetup.sprint${m}`)}</option>
                    ))}
                  </select>
                  <span className="block text-xs text-gray-500 mt-1">{t('parentSetup.sprintLengthHint')}</span>
                </label>

                <label className="flex items-start gap-2 mt-3 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={student.save_lesson_conversations}
                    onChange={(e) => onUpdate({ save_lesson_conversations: e.target.checked })}
                    className="mt-0.5"
                    data-testid="save-lesson-conversations"
                  />
                  <span className="text-sm text-gray-700">
                    {t('parentSetup.saveLessonConversations')}
                    <span className="block text-xs text-gray-500 mt-1">{t('parentSetup.saveLessonConversationsHint')}</span>
                  </span>
                </label>

                {isEssayStudioGrade(student.grade) && (
                  <label className="block mt-3">
                    <span className="text-sm text-gray-700">{t('essayStudio.setupRhetoricLabel')}</span>
                    <select
                      value={student.essay_rhetoric_from_grade}
                      onChange={(e) => onUpdate({ essay_rhetoric_from_grade: cleanEssayRhetoricGrade(Number(e.target.value)) })}
                      className="input mt-1"
                      data-testid="essay-rhetoric-from-grade"
                    >
                      {ESSAY_RHETORIC_GRADES.map((g) => (
                        <option key={g} value={g}>{t('essayStudio.setupGrade', { n: g })}</option>
                      ))}
                    </select>
                    <span className="block text-xs text-gray-500 mt-1">{t('essayStudio.setupRhetoricHint')}</span>
                  </label>
                )}
                {isEssayGrammarGrade(student.grade) && (
                  <label className="mt-3 flex items-start gap-2">
                    <input
                      type="checkbox" checked={student.essay_ready_to_write}
                      onChange={(e) => onUpdate({ essay_ready_to_write: e.target.checked })}
                      className="mt-1 h-5 w-5" data-testid="essay-ready-to-write"
                    />
                    <span>
                      <span className="text-sm text-gray-700">{t('essayStudio.setupReadyLabel', { name: student.student_name || t('essayStudio.setupThisChild') })}</span>
                      <span className="block text-xs text-gray-500 mt-1">{t('essayStudio.setupReadyHint')}</span>
                    </span>
                  </label>
                )}
              </div>
              <div>
                <label className="label">{t('parentSetup.curriculumResources')}</label>
                <input
                  type="text"
                  value={student.curriculum_resources}
                  onChange={(e) => onUpdate({ curriculum_resources: e.target.value })}
                  placeholder={t('parentSetup.curriculumResourcesPlaceholder')}
                  className="input"
                />
                <div className="flex flex-wrap gap-1.5 mt-1.5">
                  {CURRICULUM_RESOURCE_SUGGESTIONS.map((name) => {
                    const already = student.curriculum_resources
                      .split(',').map((r) => r.trim().toLowerCase()).includes(name.toLowerCase())
                    return (
                      <button
                        key={name}
                        type="button"
                        disabled={already}
                        onClick={() => onUpdate({
                          curriculum_resources: [student.curriculum_resources, name].filter(Boolean).join(', '),
                        })}
                        className={`text-xs px-2 py-1 touch:min-h-[44px] touch:px-3 rounded-full border ${
                          already
                            ? 'bg-navy-50 border-navy-200 text-navy-400 cursor-default'
                            : 'bg-white border-navy-200 text-navy-600 hover:bg-navy-50 cursor-pointer'
                        }`}
                      >
                        {already ? `✓ ${name}` : `+ ${name}`}
                      </button>
                    )
                  })}
                </div>
                <p className="text-xs text-gray-400 mt-1">{t('parentSetup.curriculumResourcesHint')}</p>
              </div>
              <div>
                <label className="label">{t('parentSetup.characterVirtues')}</label>
                <input
                  type="text"
                  value={student.character_virtues}
                  onChange={(e) => onUpdate({ character_virtues: e.target.value })}
                  placeholder={t('parentSetup.characterVirtuesPlaceholder')}
                  className="input"
                />
                <div className="flex flex-wrap gap-1.5 mt-1.5">
                  {CHARACTER_VIRTUE_SUGGESTIONS.map((name) => {
                    const already = student.character_virtues
                      .split(',').map((r) => r.trim().toLowerCase()).includes(name.toLowerCase())
                    return (
                      <button
                        key={name}
                        type="button"
                        disabled={already}
                        onClick={() => onUpdate({
                          character_virtues: [student.character_virtues, name].filter(Boolean).join(', '),
                        })}
                        className={`text-xs px-2 py-1 touch:min-h-[44px] touch:px-3 rounded-full border ${
                          already
                            ? 'bg-gold-50 border-gold-200 text-gold-500 cursor-default'
                            : 'bg-white border-gold-200 text-gold-700 hover:bg-gold-50 cursor-pointer'
                        }`}
                      >
                        {already ? `✓ ${name}` : `+ ${name}`}
                      </button>
                    )
                  })}
                </div>
                <p className="text-xs text-gray-400 mt-1">{t('parentSetup.characterVirtuesHint')}</p>
              </div>
              <div>
                <label className="label">{t('parentSetup.noteForBede')}</label>
                <textarea
                  value={student.lesson_focus}
                  onChange={(e) => onUpdate({ lesson_focus: e.target.value })}
                  placeholder={t('parentSetup.noteForBedePlaceholder')}
                  rows={2}
                  className="input resize-none"
                />
              </div>
            </div>
          )}
        </div>
      </div>

      {student.showEnrollment && student.student_name.trim() && (
        <VoiceEnrollment
          studentName={student.student_name.trim()}
          onEnrolled={onEnrolled}
          onClose={() => onUpdate({ showEnrollment: false })}
        />
      )}
    </div>
  )
}
