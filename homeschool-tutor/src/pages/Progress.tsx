import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { ArrowLeft, Lock, BookOpen, AlertCircle } from 'lucide-react'
import { useSessionStore } from '../store/sessionStore'
import RecitationHistory from '../components/RecitationHistory'
import OratorsStudioHistory from '../components/OratorsStudioHistory'
import WorkLedger from '../components/WorkLedger'
import SavedConversations from '../components/SavedConversations'
import EducatorAssessments from '../components/EducatorAssessments'
import PracticeCoach from '../components/PracticeCoach'
import QuizBuilder from '../components/QuizBuilder'
import { usePracticeCoachEnabled } from '../hooks/usePracticeCoachEnabled'
import SubjectCoverage from '../components/SubjectCoverage'
import WeeklyReport from '../components/WeeklyReport'
import FormationRecord from '../components/FormationRecord'
import MasteryOverview from '../components/MasteryOverview'
import type { MasteryArea } from '../components/MasteryOverview'
import PodWorkRoster from '../components/PodWorkRoster'
import BetaSurveyModal from '../components/BetaSurveyModal'
import { useBetaSurvey } from '../hooks/useBetaSurvey'
import { SUBJECT_MAP, CORE_AREAS } from '../types'
import { readCycle, describeWindow, DEFAULT_MASTERY_CYCLE_DAYS } from '../utils/masteryCycle'
import { isUpperSchoolGrade } from '../utils/gradeStage'
import { hasEssayStudio } from '../utils/essayRhetoric'
import EssayStudioParentCard from '../components/EssayStudioParentCard'
import type { SubjectCoverage as SubjectCoverageData } from '../services/api'
import type { NarrationAssessmentData, LearnerProfileData, LearnerBehaviorCheck, SessionConfig, MasteryProfileSummary, UsageSummary, WorkLedger as WorkLedgerData, PodWorkRoster as PodWorkRosterData } from '../types'
import {
  fetchNarrationAssessments,
  fetchLearnerProfile,
  fetchLearnerBehaviorCheck,
  fetchMasteryProfileSummary,
  fetchEvidenceAreas,
  fetchSwitchableMasterySummary,
  fetchStudentUsage,
  fetchStudentActivity,
  fetchSubjectCoverage,
  fetchPodActivity,
  buildLearnerProfile,
  isFeedbackEnabled,
} from '../services/api'

/**
 * How much recorded narration a student needs before this page offers the
 * parent the beta survey (see BetaSurveyModal.tsx and docs/BETA_SURVEY.md).
 *
 * Three sessions' worth of assessed narration, roughly. Deliberately not
 * one: the survey's first question asks how many days Bede was actually
 * used, and asking it of a family who tried it once produces a first
 * impression filed alongside findings from families who used it for a
 * month. Deliberately not ten either, since the beta is short and a bar
 * that high would mean nobody is ever asked.
 */
const MIN_ASSESSMENTS_BEFORE_SURVEY = 3

// ── Helpers ──────────────────────────────────────────────────────────────────

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
  })
}

function signalBadge(signal: NarrationAssessmentData['adaptive_signal'], t: TFunction) {
  switch (signal) {
    case 'advance':
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-emerald-100 text-emerald-700">
          &#8594; {t('progress.advance')}
        </span>
      )
    case 'repeat':
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-amber-100 text-amber-700">
          &#8617; {t('progress.repeat')}
        </span>
      )
    case 'review_prerequisite':
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-red-100 text-red-700">
          &#8592; {t('progress.review')}
        </span>
      )
  }
}

function triviumLabel(stage: LearnerProfileData['trivium_stage'], t: TFunction): string {
  return {
    grammar: t('progress.triviumGrammar'),
    logic: t('progress.triviumLogic'),
    rhetoric: t('progress.triviumRhetoric'),
  }[stage]
}

function processingLabel(style: LearnerProfileData['processing_style'], t: TFunction): string {
  return {
    visual: t('progress.processingVisual'),
    auditory: t('progress.processingAuditory'),
    reading_writing: t('progress.processingReadingWriting'),
    kinesthetic: t('progress.processingKinesthetic'),
  }[style]
}

function narrationLabel(mode: LearnerProfileData['narration_mode'], t: TFunction): string {
  return {
    sequential: t('progress.narrationSequential'),
    associative: t('progress.narrationAssociative'),
  }[mode]
}

function attentionLabel(profile: LearnerProfileData['attention_profile'], t: TFunction): string {
  return {
    short_blocks: t('progress.attentionShortBlocks'),
    sustained: t('progress.attentionSustained'),
    variable: t('progress.attentionVariable'),
  }[profile]
}

// ── Score bar — total_score / 25 ─────────────────────────────────────────────

function ScoreBar({ score }: { score: number }) {
  const pct = Math.round((score / 25) * 100)
  const color =
    score >= 20
      ? 'bg-emerald-400'
      : score >= 14
      ? 'bg-sage-400'
      : score >= 8
      ? 'bg-amber-400'
      : 'bg-red-300'
  return (
    <div className="flex items-center gap-2 min-w-0">
      <div className="flex-1 h-2 bg-gray-100 rounded-full overflow-hidden">
        <div className={`h-full rounded-full ${color} transition-all`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs text-gray-500 tabular-nums w-10 text-right shrink-0">
        {score}/25
      </span>
    </div>
  )
}

// ── Math mastery bar — 0-1 probability, colored by level ────────────────────


/**
 * This deployment is BYOK (bring your own Anthropic API key) — Bede
 * itself is never billed for any of this. Shown here because a family's
 * spend naturally tracks how often a student actually uses sessions, the
 * same frequency signal that also feeds their learner profile above —
 * so it belongs next to the rest of that student's activity, not buried
 * in a separate admin-only page. Always an estimate: console.anthropic.com
 * is the authoritative source for actual billing.
 */
function AiUsageCard({ usage, loading }: { usage: UsageSummary | null; loading: boolean }) {
  const { t } = useTranslation()
  if (loading) return null

  if (!usage || usage.total_calls === 0) {
    return (
      <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-6">
        <h2 className="text-sm font-semibold text-gray-700 mb-1.5">{t('progress.aiUsageTitle')}</h2>
        <p className="text-xs text-gray-500">
          {t('progress.noUsageYet')}
        </p>
      </div>
    )
  }

  return (
    <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-6">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-sm font-semibold text-gray-700">{t('progress.aiUsageTitle')}</h2>
        <span className="text-xs text-gray-400">
          {t('progress.interaction', { count: usage.total_calls })}
        </span>
      </div>
      <div className="flex items-baseline gap-2 mb-3">
        <span className="text-2xl font-display font-bold text-gray-800">
          ${usage.estimated_cost_usd.toFixed(2)}
        </span>
        <span className="text-xs text-gray-400">{t('progress.estimated')}</span>
      </div>
      <div className="grid grid-cols-2 gap-3 text-xs text-gray-500 mb-3">
        <div>
          <p className="text-gray-400">{t('progress.inputTokens')}</p>
          <p className="font-medium text-gray-700 tabular-nums">{usage.total_input_tokens.toLocaleString()}</p>
        </div>
        <div>
          <p className="text-gray-400">{t('progress.outputTokens')}</p>
          <p className="font-medium text-gray-700 tabular-nums">{usage.total_output_tokens.toLocaleString()}</p>
        </div>
      </div>
      <p className="text-[11px] text-gray-400 leading-relaxed">
        {t('progress.usageFooter', { count: usage.total_calls })}
      </p>
    </div>
  )
}

// ── Profile card ─────────────────────────────────────────────────────────────

function ProfileBadge({ label }: { label: string }) {
  return (
    <span className="inline-block px-2.5 py-1 bg-sage-50 border border-sage-100 text-sage-700 text-xs font-medium rounded-full">
      {label}
    </span>
  )
}

// Descriptive only — never a claim that any of these labels improves
// learning (the "learning styles" literature this profile is loosely
// modeled on doesn't support that stronger claim). Just: is Bede's own
// prompted adaptation actually showing up. Only these three styles have a
// real, comparable tool-level signal (see LearnerBehaviorCheck's own
// docstring for why auditory doesn't) — behaviorCheck is null for any
// other style, including auditory, so this is never called for those.
const TRACKABLE_STYLES: LearnerProfileData['processing_style'][] = ['kinesthetic', 'reading_writing', 'visual']

function behaviorCheckLine(style: LearnerProfileData['processing_style'], check: LearnerBehaviorCheck, t: TFunction): string {
  const since = formatDate(check.since)
  switch (style) {
    case 'kinesthetic':
      return t('progress.behaviorCheckKinesthetic', { since, count: check.count })
    case 'reading_writing':
      return t('progress.behaviorCheckReadingWriting', { since, count: check.count })
    case 'visual':
      return t('progress.behaviorCheckVisual', { since, count: check.count })
    default:
      return ''
  }
}

function LearnerProfileCard({
  profile,
  behaviorCheck,
  assessmentCount,
  token,
  studentName,
  onProfileBuilt,
}: {
  profile: LearnerProfileData | null
  behaviorCheck: LearnerBehaviorCheck | null
  assessmentCount: number
  token: string
  studentName: string
  onProfileBuilt: (p: LearnerProfileData) => void
}) {
  const { t } = useTranslation()
  const [building, setBuilding] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleBuild = async () => {
    setBuilding(true)
    setError(null)
    try {
      const result = await buildLearnerProfile(token, studentName, assessmentCount)
      onProfileBuilt(result)
    } catch (e) {
      setError(e instanceof Error ? e.message : t('progress.failedToBuildProfile'))
    } finally {
      setBuilding(false)
    }
  }

  return (
    <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-5 md:p-6">
      <h2 className="text-base font-display font-semibold text-gray-800 mb-4">{t('progress.learnerProfileTitle')}</h2>

      {profile ? (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            <ProfileBadge label={triviumLabel(profile.trivium_stage, t)} />
            <ProfileBadge label={processingLabel(profile.processing_style, t)} />
            <ProfileBadge label={narrationLabel(profile.narration_mode, t)} />
            <ProfileBadge label={attentionLabel(profile.attention_profile, t)} />
          </div>
          {profile.bede_profile_notes && (
            <p className="text-sm text-gray-600 leading-relaxed">{profile.bede_profile_notes}</p>
          )}
          {TRACKABLE_STYLES.includes(profile.processing_style) && behaviorCheck && (
            <p className="text-xs text-sage-700 bg-sage-50 border border-sage-100 rounded-lg px-3 py-2">
              {behaviorCheckLine(profile.processing_style, behaviorCheck, t)}
            </p>
          )}
          <p className="text-xs text-gray-400">
            {t('progress.basedOnSessions', { count: profile.session_count_assessed, date: formatDate(profile.assessed_at) })}
          </p>
        </div>
      ) : assessmentCount < 1 ? (
        <div className="flex items-start gap-3 text-gray-500">
          <Lock size={16} className="mt-0.5 shrink-0 text-gray-300" />
          <p className="text-sm">
            {t('progress.completeSessionToUnlock')}
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-gray-600">
            {assessmentCount < 3
              ? t('progress.tentativeRead', { count: assessmentCount })
              : t('progress.readyToSynthesize', { count: assessmentCount })}
          </p>
          {error && (
            <p className="text-xs text-red-600 flex items-center gap-1">
              <AlertCircle size={12} /> {error}
            </p>
          )}
          <button
            onClick={handleBuild}
            disabled={building}
            className="px-4 py-2 bg-sage-500 text-white text-sm font-medium rounded-xl hover:bg-sage-600 transition-colors disabled:opacity-50"
          >
            {building ? t('progress.buildingProfile') : assessmentCount < 3 ? t('progress.getInitialRecommendations') : t('progress.buildLearnerProfile')}
          </button>
        </div>
      )}
    </div>
  )
}

// ── Assessment history ────────────────────────────────────────────────────────

function AssessmentHistory({ assessments }: { assessments: NarrationAssessmentData[] }) {
  const { t } = useTranslation()
  const recent = assessments.slice(-10).reverse()

  if (!assessments.length) {
    return (
      <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-5 md:p-6">
        <h2 className="text-base font-display font-semibold text-gray-800 mb-4">{t('progress.narrationHistoryTitle')}</h2>
        <div className="flex items-start gap-3 text-gray-400">
          <BookOpen size={16} className="mt-0.5 shrink-0" />
          <p className="text-sm">
            {t('progress.noNarrationsYet')}
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-5 md:p-6">
      <h2 className="text-base font-display font-semibold text-gray-800 mb-4">
        {t('progress.narrationHistoryTitle')}
        <span className="ml-2 text-xs font-normal text-gray-400">{t('progress.lastN', { count: recent.length })}</span>
      </h2>
      <div className="space-y-3">
        {recent.map((a, i) => {
          const subjectInfo = SUBJECT_MAP[a.subject as keyof typeof SUBJECT_MAP]
          return (
            <div key={i} className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 items-center">
              {/* Row 1: subject + date | signal badge */}
              <div className="flex items-center gap-2 min-w-0">
                <span className="text-sm font-medium text-gray-700 truncate flex items-center gap-1">
                  {subjectInfo && <subjectInfo.Icon size={14} className="flex-shrink-0" />} {subjectInfo?.label ?? a.subject}
                </span>
                <span className="text-xs text-gray-400 shrink-0">{formatDate(a.assessed_at)}</span>
              </div>
              <div className="row-span-2 flex items-center">
                {signalBadge(a.adaptive_signal, t)}
              </div>
              {/* Row 2: score bar */}
              <ScoreBar score={a.total_score} />
              {/* Observation note if present */}
              {a.bede_observation && (
                <p className="col-span-2 text-xs text-gray-400 italic mt-0.5 leading-relaxed">
                  {a.bede_observation}
                </p>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

// ── Concept coverage ──────────────────────────────────────────────────────────

type TopicStatus = 'not_started' | 'introduced' | 'developing' | 'mastered'

const TOPIC_STATUS_RANK: Record<Exclude<TopicStatus, 'not_started'>, number> = {
  introduced: 1,
  developing: 2,
  mastered: 3,
}

// labelKey resolves through i18n at render time — this array is
// module-level (no hook context to call t() here directly).
const TOPIC_STATUS_STYLE: Record<TopicStatus, { labelKey: string; cls: string }> = {
  not_started: { labelKey: 'progress.statusNotStarted', cls: 'bg-gray-100 text-gray-500' },
  introduced:  { labelKey: 'progress.statusIntroduced',  cls: 'bg-amber-50 text-amber-700 border border-amber-200' },
  developing:  { labelKey: 'progress.statusDeveloping',  cls: 'bg-sky-50 text-sky-700 border border-sky-200' },
  mastered:    { labelKey: 'progress.statusMastered',    cls: 'bg-sage-100 text-sage-800 border border-sage-300' },
}

/**
 * Term mastery outcomes per foundational core area — the parent's chosen
 * topics (SessionConfig.term_mastery_topics) against the per-topic evidence
 * Bede records silently via assess_narration's term_topic fields. Exposure
 * to all topics is expected across the term; mastery is the outcome. Areas
 * with topics still untouched are flagged so the parent can see at a glance
 * where a learner is behind.
 */
function TermOutcomes({ config, assessments }: { config?: SessionConfig; assessments: NarrationAssessmentData[] }) {
  const { t } = useTranslation()
  const topics = config?.term_mastery_topics
  if (!config || !topics || Object.keys(topics).length === 0) {
    return (
      <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-6">
        <h2 className="text-sm font-semibold text-gray-700 mb-1.5">{t('progress.termMasteryOutcomesTitle')}</h2>
        <p className="text-xs text-gray-500">
          {t('progress.noMasteryTopicsSet')}
        </p>
      </div>
    )
  }

  const termWord = config.term_schedule === 'quarterly' ? t('progress.quarterWord') : t('progress.termWord')

  const statusFor = (topic: string): TopicStatus => {
    let best: TopicStatus = 'not_started'
    for (const a of assessments) {
      if (a.term_topic !== topic || !a.term_topic_level) continue
      if (best === 'not_started' || TOPIC_STATUS_RANK[a.term_topic_level] > TOPIC_STATUS_RANK[best as Exclude<TopicStatus, 'not_started'>]) {
        best = a.term_topic_level
      }
    }
    return best
  }

  // The rolling mastery-cycle window (see utils/masteryCycle.ts). The status
  // chip above answers "where is this now" and never decays; this answers
  // the different question a parent actually asks between term reports —
  // "did it move lately" — which the all-time high-water mark structurally
  // cannot. Deliberately no deadline and no target attached: it bounds how
  // far back we look, not how fast a child has to be.
  const windowDays = config.mastery_cycle_days ?? DEFAULT_MASTERY_CYCLE_DAYS
  const window = describeWindow(windowDays)
  const windowLabel = t(
    window.unit === 'week' ? 'progress.cycleWindowWeeks' : 'progress.cycleWindowDays',
    { count: window.value },
  )

  return (
    <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-6">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-sm font-semibold text-gray-700">{t('progress.termMasteryOutcomesTitle')}</h2>
        <span className="text-xs text-gray-400">
          {termWord} {config.current_term ?? 1}
        </span>
      </div>
      {/* The window is stated plainly rather than left implicit — a parent
          reading "moved" needs to know what it was measured against. */}
      <p className="text-[11px] text-gray-400 -mt-2 mb-4">
        {t('progress.cycleWindowCaption', { window: windowLabel })}
      </p>
      <div className="space-y-4">
        {CORE_AREAS.map(({ id, label }) => {
          const areaTopics = topics[id]
          if (!areaTopics || areaTopics.length === 0) return null
          const statuses = areaTopics.map((t) => ({ topic: t, status: statusFor(t) }))
          const mastered = statuses.filter((s) => s.status === 'mastered').length
          const untouched = statuses.filter((s) => s.status === 'not_started').length
          // Topics that HAVE been started but produced nothing inside the
          // window. Deliberately excludes never-started ones — those are
          // already reported as "not yet started" and saying it twice would
          // read as two problems. This is a finding about the plan (the
          // subject isn't coming up often enough), never about the child,
          // and the copy says so.
          const quiet = statuses.filter(
            (s) => s.status !== 'not_started' && readCycle(assessments, s.topic, windowDays).outcome === 'no_evidence',
          ).length
          return (
            <div key={id}>
              <div className="flex items-center justify-between mb-1.5">
                <p className="text-xs font-semibold text-navy-700">{label}</p>
                <p className="text-xs text-gray-400">
                  {t('progress.masteredOf', { mastered, total: statuses.length })}
                  {untouched > 0 && (
                    <span className="ml-2 text-amber-600 font-medium">
                      {t('progress.notYetStarted', { count: untouched })}
                    </span>
                  )}
                  {quiet > 0 && (
                    <span className="ml-2 text-gray-500">
                      {t('progress.cycleQuiet', { count: quiet, window: windowLabel })}
                    </span>
                  )}
                </p>
              </div>
              <div className="space-y-1">
                {statuses.map(({ topic, status }) => {
                  const cycle = readCycle(assessments, topic, windowDays)
                  return (
                    <div key={topic} className="flex items-center justify-between gap-2">
                      <span className="text-xs text-gray-600 truncate">{topic}</span>
                      <span className="flex items-center gap-1.5 shrink-0">
                        {/* Only movement earns a mark. "Held" is a normal,
                            healthy outcome and putting a chip on it would
                            read as a flag; "no evidence" is reported in the
                            area summary above as a note about the plan, not
                            beside the child's topic as if it were a score. */}
                        {cycle.outcome === 'moved' && (
                          <span className="text-[10px] font-medium text-sage-700">
                            {t('progress.cycleMoved')}
                          </span>
                        )}
                        <span className={`text-[10px] font-medium px-2 py-0.5 rounded-full ${TOPIC_STATUS_STYLE[status].cls}`}>
                          {t(TOPIC_STATUS_STYLE[status].labelKey)}
                        </span>
                      </span>
                    </div>
                  )
                })}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

function ConceptCoverage({ assessments }: { assessments: NarrationAssessmentData[] }) {
  const { t } = useTranslation()
  if (!assessments.length) return null

  // Group concepts by subject
  const bySubject: Record<string, Set<string>> = {}
  const allMisconceptions: string[] = []

  for (const a of assessments) {
    if (!bySubject[a.subject]) bySubject[a.subject] = new Set()
    for (const c of a.concepts_demonstrated) bySubject[a.subject].add(c)
    for (const m of a.misconceptions) {
      if (!allMisconceptions.includes(m)) allMisconceptions.push(m)
    }
  }

  const subjects = Object.keys(bySubject).filter((s) => bySubject[s].size > 0)
  if (!subjects.length) return null

  return (
    <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-5 md:p-6">
      <h2 className="text-base font-display font-semibold text-gray-800 mb-4">{t('progress.conceptCoverageTitle')}</h2>
      <div className="space-y-4">
        {subjects.map((subject) => {
          const subjectInfo = SUBJECT_MAP[subject as keyof typeof SUBJECT_MAP]
          const concepts = Array.from(bySubject[subject])
          return (
            <div key={subject}>
              <p className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-2 flex items-center gap-1">
                {subjectInfo && <subjectInfo.Icon size={12} className="flex-shrink-0" />} {subjectInfo?.label ?? subject}
              </p>
              <div className="flex flex-wrap gap-1.5">
                {concepts.map((c) => (
                  <span
                    key={c}
                    className="px-2 py-0.5 bg-parchment-100 border border-parchment-200 text-gray-700 text-xs rounded-full"
                  >
                    {c}
                  </span>
                ))}
              </div>
            </div>
          )
        })}
      </div>

      {allMisconceptions.length > 0 && (
        <div className="mt-5 pt-4 border-t border-gray-100">
          <p className="text-xs font-semibold text-gray-400 uppercase tracking-wide mb-2">
            {t('progress.areasToRevisit')}
          </p>
          <div className="flex flex-wrap gap-1.5">
            {allMisconceptions.map((m) => (
              <span
                key={m}
                className="px-2 py-0.5 bg-amber-50 border border-amber-200 text-amber-700 text-xs rounded-full"
              >
                {m}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

// ── Student selector ──────────────────────────────────────────────────────────

function StudentTabs({
  students,
  active,
  onChange,
}: {
  students: string[]
  active: string
  onChange: (name: string) => void
}) {
  if (students.length <= 1) return null
  return (
    <div className="flex flex-wrap gap-2 mb-6">
      {students.map((name) => (
        <button
          key={name}
          onClick={() => onChange(name)}
          className={`px-4 py-1.5 rounded-full text-sm font-medium transition-colors ${
            name === active
              ? 'bg-sage-500 text-white'
              : 'bg-white border border-sage-200 text-sage-700 hover:bg-sage-50'
          }`}
        >
          {name}
        </button>
      ))}
    </div>
  )
}

// ── Main page ─────────────────────────────────────────────────────────────────

export default function Progress() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const { token, podStudents } = useSessionStore()
  const practiceCoachEnabled = usePracticeCoachEnabled(token)

  const studentNames = podStudents.map((s) => s.student_name)
  // Deep-linked from the Pod Dashboard's "recommendations ready" nudge when
  // present — falls back to the first student otherwise.
  const requestedStudent = searchParams.get('student')
  const initialStudent =
    requestedStudent && studentNames.includes(requestedStudent) ? requestedStudent : studentNames[0] ?? ''
  const [activeStudent, setActiveStudent] = useState<string>(initialStudent)

  const [assessments, setAssessments] = useState<NarrationAssessmentData[]>([])
  const [profile, setProfile] = useState<LearnerProfileData | null>(null)
  const [behaviorCheck, setBehaviorCheck] = useState<LearnerBehaviorCheck | null>(null)
  const [masterySummary, setMasterySummary] = useState<MasteryProfileSummary | null>(null)
  const [compositionSummary, setCompositionSummary] = useState<MasteryProfileSummary | null>(null)
  const [phonicsSummary, setPhonicsSummary] = useState<MasteryProfileSummary | null>(null)
  const [languageSummary, setLanguageSummary] = useState<MasteryProfileSummary | null>(null)
  const [literacySummary, setLiteracySummary] = useState<MasteryProfileSummary | null>(null)
  const [musicSummary, setMusicSummary] = useState<MasteryProfileSummary | null>(null)
  const [pictureStudySummary, setPictureStudySummary] = useState<MasteryProfileSummary | null>(null)
  // The newer evidence engines (picture study, music for grades 9-12) sit
  // behind NEW_EVIDENCE_ENGINES_ENABLED, on by default; a family can switch
  // them off. The server says so by answering the picture-study summary with
  // "switched off"; until it answers, the row is shown as for any area.
  const [newEnginesOn, setNewEnginesOn] = useState(true)
  const [scienceSummary, setScienceSummary] = useState<MasteryProfileSummary | null>(null)
  const [natureStudySummary, setNatureStudySummary] = useState<MasteryProfileSummary | null>(null)
  const [logicSummary, setLogicSummary] = useState<MasteryProfileSummary | null>(null)
  const [historySummary, setHistorySummary] = useState<MasteryProfileSummary | null>(null)
  const [geographySummary, setGeographySummary] = useState<MasteryProfileSummary | null>(null)
  // History is a judged engine the server can turn off
  // (NEW_EVIDENCE_ENGINES_ENABLED): no row, and nothing asked for, unless the
  // deployment says it is on. Asked inside the one load below, never by an
  // effect of its own: a separate answer arriving later re-ran the whole load,
  // which unmounts the page body and threw away whatever the parent was doing
  // (the browser journeys' Essay Studio archive step).
  const [historyOn, setHistoryOn] = useState(false)
  const [latinSummary, setLatinSummary] = useState<MasteryProfileSummary | null>(null)
  const [greekSummary, setGreekSummary] = useState<MasteryProfileSummary | null>(null)
  const [spanishCourseSummary, setSpanishCourseSummary] = useState<MasteryProfileSummary | null>(null)
  const [computingSummary, setComputingSummary] = useState<MasteryProfileSummary | null>(null)
  const [healthLiteracySummary, setHealthLiteracySummary] = useState<MasteryProfileSummary | null>(null)
  const [workLedger, setWorkLedger] = useState<WorkLedgerData | null>(null)
  const [coverage, setCoverage] = useState<SubjectCoverageData | null>(null)
  const [podRoster, setPodRoster] = useState<PodWorkRosterData | null>(null)
  const [usage, setUsage] = useState<UsageSummary | null>(null)
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState<string | null>(null)

  // Phonics evidence only ever exists for a K-2 (foundations-stage) child —
  // see services/diagnostic/phonics.py and _phonics_checkin_note
  // (ai_service.py), both gated the same way. Skip fetching it entirely for
  // an older student rather than showing a card that can never have data.
  const activeStudentIsFoundations =
    podStudents.find((s) => s.student_name === activeStudent)?.grade_stage === 'K-2'
  // Reading & spelling (services/diagnostic/literacy.py) now records for
  // every grade: a K-2 child's own band is how they follow a story read
  // aloud and spelling (sounds and their letters in kindergarten, short words
  // from grade 1; its K-2 domains), beside
  // phonics' decoding, with which it shares nothing. The row is named for
  // what it holds at each age.
  const activeStudentGrade = podStudents.find((s) => s.student_name === activeStudent)?.grade ?? ''
  const activeStudentIsBeyondFoundations = !activeStudentIsFoundations
  const activeStudentSpells = activeStudentIsFoundations && ['K', '0', '1', '2'].includes(activeStudentGrade.trim().toUpperCase())
  // Grades 9-12: the math skill map has a 9-12 band (owner ruling
  // 2026-11-29), so the Mathematics row shows as for any other grade, and
  // Science, Nature Study and reading record against their own 9-12
  // domains (services/diagnostic/literacy.py's UPPER_DOMAINS for reading,
  // which has no spelling at these grades, so the row has its own name).
  // Work notes, coverage, writing and the rest record as usual.
  const activeStudentIsUpperSchool = isUpperSchoolGrade(
    podStudents.find((s) => s.student_name === activeStudent)?.grade ?? '')
  // The three Grade 8 course subjects (Spanish, Computing & Research,
  // Movement & Health Literacy) record evidence for grade 8 only (the
  // backend's services/diagnostic/course_engine.py), so their rows and
  // fetches are skipped for every other grade rather than shown empty.
  const activeStudentIsGrade8 =
    (podStudents.find((s) => s.student_name === activeStudent)?.grade ?? '').trim() === '8'
  // The Sound Time note is for a K-2 child whose practice is not switched
  // off. An absent setting is the server's default, todays_subjects.
  // Latin and Greek are electives a family adds on purpose, so their rows
  // (services/diagnostic/classical_languages.py) show only for a student whose
  // saved plan has the subject; a row that can never have data is left out.
  const activeSubjects = podStudents.find((s) => s.student_name === activeStudent)?.subjects ?? []
  const activeStudentTakesLatin = activeSubjects.includes('latin')
  const activeStudentTakesGreek = activeSubjects.includes('greek')
  const activeStudentHasPractice = activeStudentIsFoundations
    && (podStudents.find((s) => s.student_name === activeStudent)?.practice_offers ?? 'todays_subjects') !== 'off'

  // The rows of the unified mastery card, in a FIXED pedagogical order —
  // foundational first, never sorted by how well the child is doing. A list
  // that reshuffles as a child improves is a ranking of their own subjects.
  //
  // Phonics appears only for K-2 (an area that can never have data for this
  // student is left out rather than shown permanently empty). Reading &
  // spelling appears for every grade: at K-2 it holds the story and spelling
  // band, never decoding, so the two rows never describe the same skill.
  const masteryAreas: MasteryArea[] = [
    {
      key: 'mathematics',
      label: t('mastery.areaMathematics'),
      summary: masterySummary,
      noDataText: t('progress.noMathMasteryData', { name: activeStudent }),
      calibrationText: t('progress.mathMasteryCalibration', { name: activeStudent, count: masterySummary?.evidence_count ?? 0 }),
    },
    ...(activeStudentIsFoundations ? [{
      key: 'phonics',
      label: t('mastery.areaPhonics'),
      summary: phonicsSummary,
      noDataText: t('progress.noPhonicsMasteryData', { name: activeStudent }),
      calibrationText: t('progress.phonicsMasteryCalibration', { name: activeStudent, count: phonicsSummary?.evidence_count ?? 0 }),
    }] : []),
    {
      key: 'literacy',
      label: t(activeStudentIsUpperSchool ? 'mastery.areaReadingUpper'
        : activeStudentIsFoundations ? 'mastery.areaLiteracyEarly' : 'mastery.areaLiteracy'),
      summary: literacySummary,
      noDataText: t(activeStudentIsUpperSchool ? 'progress.noUpperReadingMasteryData'
        : activeStudentIsFoundations ? 'progress.noEarlyLiteracyMasteryData' : 'progress.noLiteracyMasteryData', { name: activeStudent }),
      calibrationText: t(activeStudentIsUpperSchool ? 'progress.upperReadingMasteryCalibration'
        : activeStudentIsFoundations ? 'progress.earlyLiteracyMasteryCalibration' : 'progress.literacyMasteryCalibration',
      { name: activeStudent, count: literacySummary?.evidence_count ?? 0 }),
    },
    {
      key: 'composition',
      label: t('mastery.areaComposition'),
      summary: compositionSummary,
      noDataText: t('progress.noCompositionMasteryData', { name: activeStudent }),
      calibrationText: t('progress.compositionMasteryCalibration', { name: activeStudent, count: compositionSummary?.evidence_count ?? 0 }),
    },
    // Science and Nature Study sit with the core subjects, after writing and
    // before the two lighter areas, because they are two of the five
    // subjects the mastery outcome is promised for. Each reports what the
    // child knows and can do, never their wonder, delight, drawing or
    // faith; see the backend's services/diagnostic/science.py and
    // nature_study.py for why that line is drawn in code.
    {
      key: 'science',
      label: t('mastery.areaScience'),
      summary: scienceSummary,
      noDataText: t('progress.noScienceMasteryData', { name: activeStudent }),
      calibrationText: t('progress.scienceMasteryCalibration', { name: activeStudent, count: scienceSummary?.evidence_count ?? 0 }),
    },
    {
      key: 'nature_study',
      label: t('mastery.areaNatureStudy'),
      summary: natureStudySummary,
      noDataText: t('progress.noNatureStudyMasteryData', { name: activeStudent }),
      calibrationText: t('progress.natureStudyMasteryCalibration', { name: activeStudent, count: natureStudySummary?.evidence_count ?? 0 }),
    },
    // Logic is grades 3-12 only (the subject is never offered for K-2, and
    // the backend's services/diagnostic/logic.py records nothing for K-2),
    // so the row is left out entirely for a K-2 child rather than shown
    // permanently empty. It reports reasoning knowledge and skill, never
    // whether a student agrees with a conclusion, faith, or character.
    ...(activeStudentIsBeyondFoundations ? [{
      key: 'logic',
      label: t('mastery.areaLogic'),
      summary: logicSummary,
      noDataText: t('progress.noLogicMasteryData', { name: activeStudent }),
      calibrationText: t('progress.logicMasteryCalibration', { name: activeStudent, count: logicSummary?.evidence_count ?? 0 }),
    }] : []),
    // History and geography are recorded from grade 3 (owner direction
    // 2026-12-08): history from Bede's lesson check-in, never the child's
    // opinions, sympathies, patriotism or faith (services/diagnostic/
    // history.py), and geography from Map Practice, where the app draws every
    // map and checks every answer (services/diagnostic/geography.py). K-2 has
    // neither row: its map practice stays in the work notes, as before.
    ...(activeStudentIsBeyondFoundations && historyOn ? [{
      key: 'history',
      label: t('mastery.areaHistory'),
      summary: historySummary,
      noDataText: t('progress.noHistoryMasteryData', { name: activeStudent }),
      calibrationText: t('progress.historyMasteryCalibration', { name: activeStudent, count: historySummary?.evidence_count ?? 0 }),
    }] : []),
    ...(activeStudentIsBeyondFoundations ? [{
      key: 'geography',
      label: t('mastery.areaGeography'),
      summary: geographySummary,
      noDataText: t('progress.noGeographyMasteryData', { name: activeStudent }),
      calibrationText: t('progress.geographyMasteryCalibration', { name: activeStudent, count: geographySummary?.evidence_count ?? 0 }),
    }] : []),
    // Latin and Greek: what the student knows and can do in each language,
    // never anything about their faith. After the core subjects and before
    // language exposure, the lighter instrument for a word met in passing.
    ...(activeStudentTakesLatin ? [{
      key: 'latin',
      label: t('mastery.areaLatin'),
      summary: latinSummary,
      noDataText: t('progress.noLatinMasteryData', { name: activeStudent }),
      calibrationText: t('progress.latinMasteryCalibration', { name: activeStudent, count: latinSummary?.evidence_count ?? 0 }),
    }] : []),
    ...(activeStudentTakesGreek ? [{
      key: 'greek',
      label: t('mastery.areaGreek'),
      summary: greekSummary,
      noDataText: t('progress.noGreekMasteryData', { name: activeStudent }),
      calibrationText: t('progress.greekMasteryCalibration', { name: activeStudent, count: greekSummary?.evidence_count ?? 0 }),
    }] : []),
    // Grade 8 course subjects. Health knowledge is what the learner can
    // explain about health and safe movement, never anything about their own
    // body or physical performance (owner ruling 2026-12-08).
    // They are on by default but can be turned off (NEW_EVIDENCE_ENGINES_ENABLED),
    // and the server serves no summary while they are off, so a row is shown only
    // once there is a summary: never an empty row for an engine that is off.
    ...(activeStudentIsGrade8 ? [
      {
        key: 'spanish_course',
        label: t('mastery.areaSpanishCourse'),
        summary: spanishCourseSummary,
        noDataText: t('progress.noSpanishCourseMasteryData', { name: activeStudent }),
        calibrationText: t('progress.spanishCourseMasteryCalibration', { name: activeStudent, count: spanishCourseSummary?.evidence_count ?? 0 }),
      },
      {
        key: 'computing',
        label: t('mastery.areaComputing'),
        summary: computingSummary,
        noDataText: t('progress.noComputingMasteryData', { name: activeStudent }),
        calibrationText: t('progress.computingMasteryCalibration', { name: activeStudent, count: computingSummary?.evidence_count ?? 0 }),
      },
      {
        key: 'health_literacy',
        label: t('mastery.areaHealthLiteracy'),
        summary: healthLiteracySummary,
        noDataText: t('progress.noHealthLiteracyMasteryData', { name: activeStudent }),
        calibrationText: t('progress.healthLiteracyMasteryCalibration', { name: activeStudent, count: healthLiteracySummary?.evidence_count ?? 0 }),
      },
    ].filter((area) => area.summary !== null) : []),
    {
      key: 'language_exposure',
      label: t('mastery.areaLanguage'),
      summary: languageSummary,
      noDataText: t('progress.noLanguageMasteryData', { name: activeStudent }),
      calibrationText: t('progress.languageMasteryCalibration', { name: activeStudent, count: languageSummary?.evidence_count ?? 0 }),
    },
    // Ungated by stage, unlike phonics/literacy: every grade listens, and
    // what changes with age is the depth of the question rather than whether
    // the subject applies. Last in the order because it is the newest and
    // the sparsest — one listening lesson a week — so it will sit
    // uncalibrated longest, and a row that says so belongs below the ones
    // that have something to show. It reports what the child KNOWS about
    // the music and never how they responded to it; see the backend's
    // services/diagnostic/music.py for why that line is drawn in code.
    {
      key: 'music_knowledge',
      label: t('mastery.areaMusic'),
      summary: musicSummary,
      noDataText: t('progress.noMusicMasteryData', { name: activeStudent }),
      calibrationText: t('progress.musicMasteryCalibration', { name: activeStudent, count: musicSummary?.evidence_count ?? 0 }),
    },
    // Picture study is Art & Music's other half and sits beside music for
    // the same reasons: every grade, one lesson a week, and it reports what
    // the child knows about a picture or sculpture, never whether they liked
    // it, their taste or their own drawing; see the backend's
    // services/diagnostic/picture_study.py. Left out entirely while the
    // newer evidence engines are switched off on this deployment.
    ...(newEnginesOn ? [{
      key: 'picture_study',
      label: t('mastery.areaPictureStudy'),
      summary: pictureStudySummary,
      noDataText: t('progress.noPictureStudyMasteryData', { name: activeStudent }),
      calibrationText: t('progress.pictureStudyMasteryCalibration', { name: activeStudent, count: pictureStudySummary?.evidence_count ?? 0 }),
    }] : []),
  ]

  useEffect(() => {
    if (!token || !activeStudent) return
    setLoading(true)
    setLoadError(null)
    setAssessments([])
    setProfile(null)
    setBehaviorCheck(null)
    setMasterySummary(null)
    setCompositionSummary(null)
    setPhonicsSummary(null)
    setLanguageSummary(null)
    setLiteracySummary(null)
    setMusicSummary(null)
    setPictureStudySummary(null)
    setScienceSummary(null)
    setNatureStudySummary(null)
    setLogicSummary(null)
    setHistorySummary(null)
    setGeographySummary(null)
    setLatinSummary(null)
    setGreekSummary(null)
    setSpanishCourseSummary(null)
    setComputingSummary(null)
    setHealthLiteracySummary(null)
    setWorkLedger(null)
    setCoverage(null)
    setPodRoster(null)
    setUsage(null)

    Promise.all([
      fetchNarrationAssessments(token, activeStudent),
      fetchLearnerProfile(token, activeStudent),
      fetchLearnerBehaviorCheck(token, activeStudent),
      fetchMasteryProfileSummary(token, activeStudent, 'mathematics'),
      fetchMasteryProfileSummary(token, activeStudent, 'composition'),
      activeStudentIsFoundations
        ? fetchMasteryProfileSummary(token, activeStudent, 'phonics')
        : Promise.resolve(null),
      fetchMasteryProfileSummary(token, activeStudent, 'language_exposure'),
      fetchMasteryProfileSummary(token, activeStudent, 'literacy'),
      fetchMasteryProfileSummary(token, activeStudent, 'music_knowledge'),
      fetchSwitchableMasterySummary(token, activeStudent, 'picture_study'),
      fetchMasteryProfileSummary(token, activeStudent, 'science'),
      fetchMasteryProfileSummary(token, activeStudent, 'nature_study'),
      activeStudentIsBeyondFoundations
        ? fetchMasteryProfileSummary(token, activeStudent, 'logic')
        : Promise.resolve(null),
      activeStudentIsBeyondFoundations
        ? fetchEvidenceAreas(token).then((areas) => (areas.history
          ? fetchMasteryProfileSummary(token, activeStudent, 'history').then((summary) => ({ on: true, summary }))
          : { on: false, summary: null }))
        : Promise.resolve({ on: false, summary: null }),
      activeStudentIsBeyondFoundations
        ? fetchMasteryProfileSummary(token, activeStudent, 'geography')
        : Promise.resolve(null),
      // Fetched for every student and shown only when the plan has the
      // subject: gating the fetch would put the plan in this effect's
      // dependencies, and a dependency that changes after the first load
      // reloads the whole page (and remounts what a parent is using).
      fetchMasteryProfileSummary(token, activeStudent, 'latin'),
      fetchMasteryProfileSummary(token, activeStudent, 'greek'),
      activeStudentIsGrade8
        ? fetchMasteryProfileSummary(token, activeStudent, 'spanish_course')
        : Promise.resolve(null),
      activeStudentIsGrade8
        ? fetchMasteryProfileSummary(token, activeStudent, 'computing')
        : Promise.resolve(null),
      activeStudentIsGrade8
        ? fetchMasteryProfileSummary(token, activeStudent, 'health_literacy')
        : Promise.resolve(null),
      fetchStudentActivity(token, activeStudent),
      fetchSubjectCoverage(token, activeStudent),
      // The pod roster is about the whole pod, not the active student —
      // fetched once here rather than per-student so switching students
      // doesn't refetch identical data.
      podStudents.length > 1
        ? fetchPodActivity(token, podStudents.map((s) => s.student_name))
        : Promise.resolve(null),
      fetchStudentUsage(token, activeStudent),
    ])
      .then(([a, p, bc, m, c, ph, lang, lit, mus, pic, sci, nat, lg, hist, geo, lat, grk, spa, comp, health, act, cov, pod, u]) => {
        setAssessments(a)
        setProfile(p)
        setBehaviorCheck(bc)
        setMasterySummary(m)
        setCompositionSummary(c)
        setPhonicsSummary(ph)
        setLanguageSummary(lang)
        setLiteracySummary(lit)
        setMusicSummary(mus)
        setNewEnginesOn(pic !== 'off')
        setPictureStudySummary(pic === 'off' ? null : pic)
        setScienceSummary(sci)
        setNatureStudySummary(nat)
        setLogicSummary(lg)
        setHistoryOn(hist.on)
        setHistorySummary(hist.summary)
        setGeographySummary(geo)
        setLatinSummary(lat)
        setGreekSummary(grk)
        setSpanishCourseSummary(spa)
        setComputingSummary(comp)
        setHealthLiteracySummary(health)
        setWorkLedger(act)
        setCoverage(cov)
        setPodRoster(pod)
        setUsage(u)
      })
      .catch((e) => {
        setLoadError(e instanceof Error ? e.message : t('progress.failedToLoadProgress'))
      })
      .finally(() => setLoading(false))
  }, [token, activeStudent, activeStudentIsFoundations, activeStudentIsBeyondFoundations, activeStudentIsUpperSchool, activeStudentIsGrade8])

  // ── The beta survey prompt ────────────────────────────────────────────
  // Asked here rather than mid-session for two reasons: a parent on this
  // page has come to look at how their children are doing, which is the
  // frame the survey's own questions sit in, and a child must never meet
  // it — this page is already parent-only.
  //
  // Gated on real evidence rather than on time or on visit count: the
  // survey asks what Bede did to a family's teaching, and a family whose
  // children have not narrated to it yet has no answer to give. Narration
  // assessments are written by Bede itself during a session, so a non-empty
  // history means the product was genuinely used, not merely opened.
  const { due: surveyDue, close: closeSurvey, defer: deferSurvey } = useBetaSurvey()
  const hasRealUsage = assessments.length >= MIN_ASSESSMENTS_BEFORE_SURVEY
  // Whether the modal is on screen, tracked separately from whether the
  // survey is still due. They come apart the moment a parent submits:
  // answering records "never ask again" immediately (so closing the tab
  // from the thank-you screen still counts), but the modal has to stay up
  // to show that thank-you and its link to the longer survey.
  const [surveyOpen, setSurveyOpen] = useState(false)
  const surveyOfferedRef = useRef(false)

  useEffect(() => {
    // Checked only once the gate is otherwise open, so a deployment with no
    // FEEDBACK_EMAIL configured is never asked about at all — and so a
    // parent who has already answered costs no request either.
    if (!surveyDue || !hasRealUsage || surveyOfferedRef.current || loading) return
    let cancelled = false
    isFeedbackEnabled().then((enabled) => {
      if (cancelled || !enabled) return
      // A ref, not state: this must stay true after answering flips
      // surveyDue false, or the effect would re-fire and reopen the modal
      // on the next render.
      surveyOfferedRef.current = true
      setSurveyOpen(true)
    })
    return () => { cancelled = true }
  }, [surveyDue, hasRealUsage, loading])

  return (
    <div className="min-h-screen bg-parchment-50 p-4 md:p-8">
      <div className="max-w-2xl mx-auto">
        {/* Header */}
        <div className="flex items-center gap-3 mb-6">
          <button
            onClick={() => navigate('/pod')}
            className="p-2 min-w-[44px] min-h-[44px] flex items-center justify-center rounded-lg text-gray-400 hover:text-gray-600 hover:bg-white transition-colors"
            aria-label={t('progress.backToPod')}
          >
            <ArrowLeft size={18} />
          </button>
          <div>
            <h1 className="text-2xl font-display font-bold text-gray-800">{t('progress.title')}</h1>
            {activeStudent && (
              <p className="text-sm text-gray-500">{activeStudent}</p>
            )}
          </div>
        </div>

        {/* Student selector */}
        <StudentTabs
          students={studentNames}
          active={activeStudent}
          onChange={(name) => setActiveStudent(name)}
        />

        {/* No students configured */}
        {!activeStudent && (
          <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-8 text-center">
            <p className="text-gray-500 text-sm">{t('progress.noStudentsYet')}</p>
            <button
              onClick={() => navigate('/setup')}
              className="mt-4 px-4 py-2 min-h-[44px] bg-sage-500 text-white text-sm rounded-xl hover:bg-sage-600 transition-colors"
            >
              {t('progress.goToSetup')}
            </button>
          </div>
        )}

        {/* Loading */}
        {loading && activeStudent && (
          <div className="space-y-4">
            {[1, 2, 3].map((n) => (
              <div key={n} className="bg-white rounded-2xl border border-sage-100 shadow-sm p-6 animate-pulse">
                <div className="h-4 bg-gray-100 rounded w-1/3 mb-4" />
                <div className="h-3 bg-gray-100 rounded w-full mb-2" />
                <div className="h-3 bg-gray-100 rounded w-2/3" />
              </div>
            ))}
          </div>
        )}

        {/* Error */}
        {loadError && !loading && (
          <div className="bg-white rounded-2xl border border-red-100 shadow-sm p-5 flex items-start gap-3">
            <AlertCircle size={16} className="text-red-400 mt-0.5 shrink-0" />
            <p className="text-sm text-red-600">{loadError}</p>
          </div>
        )}

        {/* Content */}
        {!loading && !loadError && activeStudent && token && (
          <div className="space-y-4">
            <LearnerProfileCard
              profile={profile}
              behaviorCheck={behaviorCheck}
              assessmentCount={assessments.length}
              token={token}
              studentName={activeStudent}
              onProfileBuilt={(p) => setProfile(p)}
            />
            <TermOutcomes
              config={podStudents.find((s) => s.student_name === activeStudent)}
              assessments={assessments}
            />
            {/* One picture instead of five near-identical cards — see
                MasteryOverview.tsx for why the fragmentation was worth
                removing rather than restyling. Every area's own detail is
                still here, one tap into its row. */}
            {activeStudentIsUpperSchool && (
              <p className="mb-3 rounded-lg border border-gray-200 bg-parchment-100 p-3 text-sm text-gray-700" data-testid="upper-school-note">
                {t('progress.upperSchoolNote', { name: activeStudent })}
                {newEnginesOn && ` ${t('progress.upperSchoolNoteArtMusic')}`}
              </p>
            )}
            {token && activeStudent && <WeeklyReport key={activeStudent} token={token} studentName={activeStudent} />}
            <MasteryOverview areas={masteryAreas} loading={loading} studentName={activeStudent} />
            {/* Instructor-entered measures are NOT incorporated into these
                diagnostic mastery estimates. They remain independently
                sourced evidence, subject to parent review and correction. */}
            <EducatorAssessments token={token} studentName={activeStudent} />
            {/* Parent-only: a photographed, graded quiz becomes practice the
                parent approves before the child sees any of it. See
                docs/PRACTICE_COACH.md. */}
            {practiceCoachEnabled === true && (
              <>
                <PracticeCoach token={token} studentName={activeStudent} />
                <QuizBuilder token={token} studentName={activeStudent} />
              </>
            )}
            {/* Essay Studio (grades 3-12): the drafts, Bede's readings waiting
                for approval, the Decided record, and where the child is
                working. Grades 3-5 are included: a parent approves their
                readings here too. Renders nothing when there are no drafts. */}
            {hasEssayStudio(podStudents.find((s) => s.student_name === activeStudent)?.grade) && (
              <EssayStudioParentCard key={activeStudent} token={token} studentName={activeStudent} />
            )}
            <SubjectCoverage coverage={coverage} loading={loading} studentName={activeStudent} />
            {/* The formation routine's days and catalog items: a record of the
                routine, never of the child (services/formation_record.py). */}
            <FormationRecord key={activeStudent} token={token} studentName={activeStudent} />
            <WorkLedger ledger={workLedger} loading={loading} studentName={activeStudent} />
            {token && activeStudent && <RecitationHistory token={token} studentName={activeStudent} />}
            {token && activeStudent && <OratorsStudioHistory token={token} studentName={activeStudent} />}
            {/* Only for a child whose parent turned on saving (or who still
                has conversations saved from before it was turned off). */}
            <SavedConversations key={activeStudent} token={token} studentName={activeStudent} />
            {/* K-2 Sound Time records one round per sign-in, the first one
                answered (owner ruling 2026-11-16); further rounds are practice only and write
                nothing, so they are absent from the ledger and the mastery
                picture above. Said here so a parent who watched more rounds
                than appear knows why. */}
            {activeStudentHasPractice && (
              <p className="text-xs text-gray-500 px-1" data-testid="sound-time-record-note">
                {t('progress.soundTimeRecordNote')}
              </p>
            )}
            {/* Number Time (K-2 practical math) keeps the same one-round rule. */}
            {activeStudentHasPractice && (
              <p className="text-xs text-gray-500 px-1" data-testid="number-time-record-note">
                {t('progress.numberTimeRecordNote')}
              </p>
            )}
            {/* Sound Time's spelling step (kindergarten to grade 2) keeps the same rule. */}
            {activeStudentHasPractice && activeStudentSpells && (
              <p className="text-xs text-gray-500 px-1" data-testid="spelling-record-note">
                {t('progress.spellingRecordNote')}
              </p>
            )}
            {/* Letter Time (K-2 handwriting) keeps the same one-round rule, and
                records only that a round was done: nothing about the writing. */}
            {activeStudentHasPractice && (
              <p className="text-xs text-gray-500 px-1" data-testid="letter-time-record-note">
                {t('progress.letterTimeRecordNote')}
              </p>
            )}
            {podStudents.length > 1 && <PodWorkRoster roster={podRoster} loading={loading} />}
            <AiUsageCard usage={usage} loading={loading} />
            <AssessmentHistory assessments={assessments} />
            <ConceptCoverage assessments={assessments} />
          </div>
        )}
      </div>

      {surveyOpen && token && (
        <BetaSurveyModal
          token={token}
          onAnswered={closeSurvey}
          onClose={() => { closeSurvey(); setSurveyOpen(false) }}
          onDefer={() => { deferSurvey(); setSurveyOpen(false) }}
        />
      )}
    </div>
  )
}
