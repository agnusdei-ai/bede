import { MIC_GETTING_READY, micStatusClass, micStatusFor } from '../utils/micStatus'
import { CHAT_AVATAR_HIDE, CHAT_BAR, CHAT_HINT_HIDE, CHAT_ROW, CHAT_TARGET, TEXT_BOX_WIDTH, TEXT_GROUP } from '../utils/chatBarLayout'
import { useState, useRef, useEffect, useCallback, useMemo, memo, lazy, Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { Send, Loader2, Mic, Radio, Volume2, VolumeX, PenLine, FileUp, ImagePlus, X, Sparkles, Drama, Pause, Play } from 'lucide-react'
import {
  streamTutorChat, updateVoiceNarrationPreference, extractNarrationText,
  ParentalConsentRequiredError, fetchMathLesson, answerMathTask,
} from '../services/api'
import { getApiMessages, previousSubjectOf, useSessionStore } from '../store/sessionStore'
import { useHybridVoiceInput } from '../hooks/useHybridVoiceInput'
import { useTranscriptWords } from '../hooks/useTranscriptWords'
import { useTextToSpeech, voiceSpeaks, type SpeechStream } from '../hooks/useTextToSpeech'
import { stopAllTones } from '../utils/toneEngine'
import { earTransport, handwritingTransport, instrumentTransport, logicTransport, mapTransport, musicTransport, phonicsTransport, spellingTransport } from '../services/practiceTransports'
import { useChatTheme } from '../hooks/useChatTheme'
import { useVoiceModePreference } from '../hooks/useVoiceModePreference'
import { isDuplicateUtterance } from '../utils/dedupe'
import { readerFacingError } from '../utils/networkFailure'
import { renderEmphasis } from '../utils/renderEmphasis'
import VisualAidCard from './VisualAidCard'
import PracticeDelivery from './PracticeDelivery'
import EssayStudioCardActions from './EssayStudioCardActions'
import { usePracticeCoachEnabled } from '../hooks/usePracticeCoachEnabled'
import { dismissKeyboard } from '../hooks/dismissKeyboard'
import { logDebug } from '../hooks/debugBus'
import { createHoldHandlers } from '../utils/holdGesture'
import { displayNameOf } from '../utils/displayName'
import { draftOwnerFor, loadDraft, saveDraft } from '../utils/chatDraft'
import { useCanvasAfterSpeech } from '../hooks/useCanvasAfterSpeech'
import { PAUSE_CHUNK_TYPE, pausedNoticeClass, pauseToggleClass } from '../utils/lessonPause'
import { householdOratorTransport } from '../services/oratorsStudioApi'
import { classicalTransport, type ClassicalLanguage } from '../services/classicalPracticeApi'

// The on-demand screens load only when first opened, so the chat's own
// bundle stays small. A chunk that fails to load (a tab left open across an
// update) reaches App's ErrorBoundary, which reloads once for a new release
// (utils/staleBuild.ts), exactly as the lazy routes do.
const MapPractice = lazy(() => import('./MapPractice'))
const LogicPractice = lazy(() => import('./LogicPractice'))
const MusicPractice = lazy(() => import('./MusicPractice'))
const InstrumentPractice = lazy(() => import('./InstrumentPractice'))
const EarTraining = lazy(() => import('./EarTraining'))
const K2PhonicsPractice = lazy(() => import('./K2PhonicsPractice'))
const K2SpellingPractice = lazy(() => import('./K2SpellingPractice'))
const K2MathPractice = lazy(() => import('./K2MathPractice'))
const K2HandwritingPractice = lazy(() => import('./K2HandwritingPractice'))
const HandwritingCanvas = lazy(() => import('./HandwritingCanvas'))
const EssayStudio = lazy(() => import('./EssayStudio'))
const RecitationPractice = lazy(() => import('./RecitationPractice'))
const OratorsStudio = lazy(() => import('./OratorsStudio'))
const ClassicalPractice = lazy(() => import('./ClassicalPractice'))

/** Shown for the moment an on-demand screen's code is loading. */
function StudioLoading() {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-white/70" aria-busy="true">
      <Loader2 size={24} className="animate-spin text-navy-500" aria-hidden="true" />
    </div>
  )
}

// How long Bede waits, in silence, after a turn ends before gently picking
// the thread back up (the [CONTINUE] sentinel — see ai_service.py's rule
// on it) rather than leaving the child sitting in dead air indefinitely.
// Capped at MAX_CONSECUTIVE_CONTINUES in a row so this can't loop forever
// talking to itself if the child has actually walked away — it resets the
// moment they send a real response or a new subject opener fires. Mirrors
// demo/src/App.tsx's IDLE_CONTINUE_MS/MAX_CONSECUTIVE_AUTO_CONTINUES.
const INACTIVITY_TIMEOUT_MS = 60_000
const MAX_CONSECUTIVE_CONTINUES = 2
// Continuous "Voice on" mode's circuit breaker — falls back to hold-to-talk
// after this many consecutive mic failures in a row rather than looping
// silently. See the micError effect and the continuous-mode auto-start
// effect below.
const MAX_CONSECUTIVE_VOICE_FAILURES = 3
// Defense-in-depth against a rapid restart loop (the exact failure class
// the earlier "voice mode" bred by restarting on a bare timer) — even
// though the auto-start effect below is driven by state transitions, not a
// timer, this floor guarantees consecutive auto-starts are never closer
// together than this.
const MIN_MS_BETWEEN_AUTO_STARTS = 800
// How many turns in a row may end with nobody speaking before continuous mode
// stands down to hold-to-talk.
//
// Necessary because the endpoint is what makes silence CHEAP to detect: the
// mic now gives up after 12s instead of 120s, so without a stop condition an
// empty room would re-arm the mic, open a streaming session and tear it down
// again five times a minute, indefinitely. Three is enough to be sure the
// child has actually gone rather than paused between thoughts, and standing
// down is the honest response — hold-to-talk still works the instant they
// come back and press it.
const MAX_CONSECUTIVE_SILENT_TURNS = 3

/** The most a child's chat message may hold: TutorRequest.child_message's
 *  max_length in homeschool-api/models/schemas.py. A test reads that file and
 *  fails if the two disagree. */
export const MAX_CHILD_MESSAGE_CHARS = 6000

/** Identifies the session a lesson turn belongs to: who is signed in, which
 *  learner, and which sitting. Read from the store at the moment it is asked. */
function turnOwnerKey(): string {
  const { token, sessionConfig, sessionId } = useSessionStore.getState()
  return `${token ?? ''}|${sessionConfig?.student_name ?? ''}|${sessionId ?? ''}`
}

export default function SocraticChat({
  breakActive = false,
  gradeStage,
  remainingSecs = null,
}: { breakActive?: boolean; gradeStage?: string; remainingSecs?: number | null }) {
  const { t, i18n } = useTranslation()
  // Read through a ref rather than the prop inside the send callbacks below.
  // They are useCallback-memoized and deliberately read live store state via
  // getState() for the same reason: this value changes every second, so a
  // captured copy would either go stale or rebuild the whole callback chain
  // once a second. Assigned during render (not in an effect) so a turn sent
  // immediately after a tick still reads the tick's own value.
  const remainingSecsRef = useRef<number | null>(remainingSecs)
  remainingSecsRef.current = remainingSecs
  // What the child has typed or dictated but not sent survives a reload or a
  // crash (utils/chatDraft.ts). The text is held together with the owner it
  // belongs to (who is signed in, and which learner), so that when either
  // changes while this chat stays open, the previous child's words are never
  // shown in the box or saved under the next one. Kept across a change of
  // subject, like the box itself. The owner is worked out below the store read.
  const [draft, setDraft] = useState(() => {
    const st = useSessionStore.getState()
    const owner = draftOwnerFor(st.role, st.token, st.sessionConfig?.student_name)
    return { owner, text: loadDraft(owner) }
  })
  const setInput = useCallback((next: string | ((prev: string) => string)) => {
    setDraft((d) => ({ owner: d.owner, text: typeof next === 'function' ? next(d.text) : next }))
  }, [])
  const [showCanvas, setShowCanvas] = useState(false)
  // Map practice (K-2) opens over the chat the same way the canvas does.
  const [showMapPractice, setShowMapPractice] = useState(false)
  // K-2 phonics practice, opened by Bede's invite_practice card (area "phonics").
  const [showPhonics, setShowPhonics] = useState(false)
  // Sound Time's spelling step (grades 1 and 2), opened from the end of a
  // Sound Time round when Bede's voice can speak.
  const [showSpelling, setShowSpelling] = useState(false)
  const [showRecitation, setShowRecitation] = useState(false)
  // K-2 practical math, opened by the same card with area "math".
  const [showMath, setShowMath] = useState(false)
  // K-2 handwriting (Letter Time), opened by the same card with area
  // "handwriting". What the child writes stays in that screen, on the device.
  const [showHandwriting, setShowHandwriting] = useState(false)
  // Reasoning Practice (grades 3-12), opened by Bede's invite_logic_practice
  // card in a Logic lesson. Built and checked by the server.
  const [showLogic, setShowLogic] = useState(false)
  // Music Practice (grades 3-12), opened by Bede's invite_music_practice card
  // in an Art & Music lesson. Built and checked by the server; no sound.
  const [showMusic, setShowMusic] = useState(false)
  // Instrument Practice (kindergarten to grade 12), opened by Bede's
  // invite_instrument_practice card in an Art & Music lesson. The keys sound
  // tones the app makes itself; the server builds and checks every phrase.
  const [showInstrument, setShowInstrument] = useState(false)
  // Ear Training (grades 3-12), opened by Bede's invite_ear_training card in an
  // Art & Music lesson. The tones are made by this browser (utils/toneEngine.ts),
  // never Bede's voice; every answer is checked by the server and none is kept.
  const [showEar, setShowEar] = useState(false)
  // A Latin or Greek practice round (any grade), opened by Bede's
  // invite_classical_practice card. Built and checked by the server.
  const [classicalLanguage, setClassicalLanguage] = useState<ClassicalLanguage | null>(null)
  // Essay Studio (grades 6-12), opened from its card by the student, never
  // when the card streams in. Holds the draft being written.
  // The open essay lives in the store so the header's Essay Studio button
  // (TutorSession) can open it too.
  const essayDraftId = useSessionStore((st) => st.essayDraftId)
  const setEssayDraftId = useSessionStore((st) => st.setEssayDraftId)
  // Orator's Studio (grades 3-12), opened by the student from Bede's card or
  // the header's button, never when the card streams in.
  const oratorsStudioOpen = useSessionStore((st) => st.oratorsStudioOpen)
  const setOratorsStudioOpen = useSessionStore((st) => st.setOratorsStudioOpen)
  // Grades 3-12, for the in-lesson button (the server still decides).
  const oratorGrade = useSessionStore((st) => !['K', '1', '2'].includes((st.sessionConfig?.grade ?? 'K').trim().toUpperCase()))
  // Bumped when the studio closes, so the card asks the server again (a new
  // draft now reads "Continue writing").
  const [essayCardRefresh, setEssayCardRefresh] = useState(0)
  // A K-2 round or Essay Studio is open: the chat waits (no auto-continue,
  // no mic prewarm or auto-start, no idle [CONTINUE]) and Bede's voice stays
  // quiet.
  const practiceOpen = showPhonics || showSpelling || showMath || showHandwriting || showLogic || showMusic || showInstrument || showEar || showRecitation || essayDraftId !== null || oratorsStudioOpen
    || classicalLanguage !== null
  // Read at fire time by the idle [CONTINUE] timer, whose callback was armed
  // when the turn ended and so holds that moment's sendContinue: Essay Studio
  // is opened by a press AFTER the turn ends, so the closure alone would
  // still see it closed.
  const practiceOpenRef = useRef(practiceOpen)
  practiceOpenRef.current = practiceOpen
  const { bubble } = useChatTheme()
  const [pendingDrawing, setPendingDrawing] = useState<string | null>(null)
  const [uploadingNarration, setUploadingNarration] = useState(false)
  // A finished voice recording sits here for review — Send or Cancel —
  // instead of going straight to Bede the instant the mic is released.
  const [pendingVoiceTranscript, setPendingVoiceTranscript] = useState<string | null>(null)
  const narrationFileInputRef = useRef<HTMLInputElement>(null)
  const photoInputRef = useRef<HTMLInputElement>(null)
  const [photoError, setPhotoError] = useState('')
  const [pendingPdfName, setPendingPdfName] = useState<string | null>(null)
  const bottomRef = useRef<HTMLDivElement>(null)
  const abortRef = useRef<AbortController | null>(null)
  // A turn still in flight ends with the chat. Without this, a turn (and its
  // up-to-25-second retry loop in services/api.ts) outlived the screen: it
  // kept reading after a logout or a move to another page, and wrote its
  // reply into whatever session the store held by then.
  // Deferred one tick and cancelled on a remount, because React's development
  // StrictMode unmounts and remounts once straight away, and aborting there
  // would cancel the lesson's opening message for good.
  const unmountAbortRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => {
    if (unmountAbortRef.current) clearTimeout(unmountAbortRef.current)
    return () => { unmountAbortRef.current = setTimeout(() => abortRef.current?.abort(), 0) }
  }, [])
  const advanceSubjectRef = useRef(false)  // set when Bede signals mastery/frustration mid-stream
  const advanceTargetRef = useRef<import('../types').Subject | undefined>(undefined)  // the subject Bede named, if any
  const inactivityTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const consecutiveContinuesRef = useRef(0)
  // The child asked Bede to pause (the Pause button, or the server's `pause`
  // chunk after "wait", "give me a minute"…; see utils/lessonPause.ts).
  // While paused nothing is Bede-initiated: no idle [CONTINUE], no Voice-on
  // auto-start, no mic prewarm. The pause ends on the child's own action:
  // the same button (now labelled Resume), sending a message, or pressing
  // the mic. The ref is read at fire time by timers armed before the pause
  // began.
  const [lessonPaused, setLessonPausedState] = useState(false)
  const lessonPausedRef = useRef(false)
  // Set by a pause and NOT cleared by Resume: after Resume, Bede still does
  // nothing on its own (no prewarmed or Voice-on mic, no [CONTINUE]) until
  // the child sends something or presses the mic (owner ruling 2026-12-02:
  // Resume never makes Bede speak or listen by itself).
  const [waitingForChild, setWaitingForChildState] = useState(false)
  const setLessonPaused = useCallback((paused: boolean) => {
    lessonPausedRef.current = paused
    setLessonPausedState(paused)
    if (paused) setWaitingForChildState(true)
    // AppShell reads this to let a paused child lesson sleep, not sign out.
    useSessionStore.getState().setLessonPausedFlag(paused)
  }, [])
  // The child acted (sent something, pressed the mic): the pause, and the
  // quiet after Resume, are over.
  const childIsBack = useCallback(() => {
    setLessonPaused(false)
    setWaitingForChildState(false)
  }, [setLessonPaused])
  // The paused notice takes room above the chat box; keep Bede's last
  // words in view.
  useEffect(() => {
    if (lessonPaused) bottomRef.current?.scrollIntoView({ block: 'end' })
  }, [lessonPaused])
  // Leaving the chat leaves nothing paused behind for AppShell to see.
  useEffect(() => () => useSessionStore.getState().setLessonPausedFlag(false), [])
  // Mirrors `input` for the inactivity timer's callback, which reads it at
  // fire time rather than closing over it — avoids re-arming the timer on
  // every keystroke while still correctly skipping a child mid-typing.
  const inputRef = useRef('')
  useEffect(() => { inputRef.current = draft.text }, [draft.text])

  // ── Voice input: tap to speak ─────────────────────────────────────────────
  // One tap starts listening for a single utterance; a finished transcript
  // sends itself immediately and the mic returns to idle — no hands-free
  // restart loop. This used to auto-restart listening indefinitely after
  // every turn ("voice mode"), which meant every one of those restarts had
  // to re-run the same handful of timing-fragile "is the browser still
  // listening?" heuristics (see useHybridVoiceInput.ts) — any hiccup on any
  // restart surfaced as a recurring, hard-to-pin-down audio bug. Tap-to-
  // speak keeps every one of those heuristics scoped to a single, bounded
  // utterance instead, matching how Claude's own voice input and common
  // EdTech dictation controls behave (tap to record, tap/pause to send —
  // not a continuous open mic). Typing, Send, drawing, and file upload all
  // keep working normally alongside it.
  // Tracks whether a turn (streaming and/or Bede's spoken reply) is in
  // flight, so the effect below can detect the moment it fully ends —
  // see its own comment for why this needs both isStreaming and isSpeaking.
  const turnActiveRef = useRef(false)

  // ── Voice mode: hold-to-talk (default) vs. opt-in continuous "Voice on" ──
  // See useVoiceModePreference.ts for the persistence model and why
  // continuous mode is safe to reintroduce now despite the tap-to-speak
  // comment above: the restart this time is driven by an explicit state
  // transition (Bede's turn actually finishing, tracked by turnActiveRef),
  // never a bare timer.
  const { setMode: setVoiceMode, isContinuous } = useVoiceModePreference()
  const consecutiveVoiceFailuresRef = useRef(0)
  const consecutiveSilentTurnsRef = useRef(0)
  const lastAutoStartRef = useRef(0)
  // send() is defined further down (after useHybridVoiceInput, which needs
  // onFinal above it) — this ref lets continuous mode's onFinal call the
  // CURRENT send() without a forward-reference error. Same pattern
  // useHybridVoiceInput.ts itself uses for releaseRef.
  const sendRef = useRef<(overrideMsg?: string) => void>(() => {})

  const {
    token,
    role,
    sessionConfig,
    currentSubject,
    subjectStart,
    displayMessages,
    isStreaming,
    timeOfDay,
    localDate,
    sessionId,
    addUserMessage,
    appendAssistantChunk,
    addToolMessage,
    addVisualAidMessage,
    finalizeAssistantMessage,
    setStreaming,
    setVoiceActive,
    nextSubject,
    setSessionConfig,
  } = useSessionStore()
  const draftOwner = draftOwnerFor(role, token, sessionConfig?.student_name)
  if (draft.owner !== draftOwner) {
    // A different learner, or a different sign-in, with this chat still open:
    // switch to that owner's own draft before anything is shown or saved.
    setDraft({ owner: draftOwner, text: loadDraft(draftOwner) })
  }
  const input = draft.owner === draftOwner ? draft.text : ''
  // Saved under the owner the text belongs to, never the one now signed in.
  useEffect(() => { saveDraft(draft.owner, draft.text) }, [draft])
  // Approved practice shows only while Practice Coach is on for this install.
  const practiceCoachEnabled = usePracticeCoachEnabled(role === 'child' ? token : null)

  // ── Text-to-speech: Bede speaks its responses ────────────────────────────
  const {
    speak, openSpeechStream, stop: stopSpeech, toggle: toggleTTSLocal, isSpeaking,
    enabled: ttsEnabled, isSupported: ttsSupported,
  } = useTextToSpeech(token, sessionConfig?.voice_narration_enabled ?? true)
  // The writing pad Bede invites the child to opens once Bede has finished
  // saying what to draw or write, never under his voice (useCanvasAfterSpeech).
  const invitedCanvas = useCanvasAfterSpeech(isSpeaking, () => setShowCanvas(true))
  // Bede's voice as the tone engine sees it (shared by Ear Training and Instrument
  // Practice): a tone stops it and never plays over it.
  const isSpeakingRef = useRef(false)
  isSpeakingRef.current = isSpeaking
  const toneVoice = useMemo(() => ({ stop: stopSpeech, isSpeaking: () => isSpeakingRef.current }), [stopSpeech])
  // Bede's chat voice stops when a round opens, so two voices never talk
  // over each other.
  useEffect(() => { if (practiceOpen) stopSpeech() }, [practiceOpen, stopSpeech])
  // A break ends any tone and closes both tone rounds, like the studios.
  useEffect(() => { if (breakActive) { stopAllTones(); setShowEar(false); setShowInstrument(false) } }, [breakActive])
  const closeEssay = useCallback(() => {
    setEssayDraftId(null)
    setEssayCardRefresh((n) => n + 1)
  }, [])
  // A break covers the lesson; the studio must never sit above the break
  // card. Closing it unmounts the studio, which saves what is unsaved.
  useEffect(() => { if (breakActive && essayDraftId) closeEssay() }, [breakActive, essayDraftId, closeEssay])
  // Nor Orator's Studio: a break closes it (nothing in it needs saving).
  useEffect(() => { if (breakActive && oratorsStudioOpen) setOratorsStudioOpen(false) }, [breakActive, oratorsStudioOpen, setOratorsStudioOpen])
  // Every feature speaks in Bede's own voice, the same voice as the chat
  // (owner direction 2026-11-18), with no other voice as a default: a
  // practice round goes through useTextToSpeech exactly as a chat reply does.
  // Each line replaces the one before it, so a tapped answer's "That's it!"
  // is heard when it is tapped. With Bede's voice off the round is shown
  // without speech and the server leaves out questions that work only by ear.
  const speakInBedesVoice = useCallback((text: string) => { stopSpeech(); speak(text) }, [stopSpeech, speak])
  // Whether Bede's voice can speak right now (GET /tutor/voice, the same
  // answer the voice hook reads). Installed Bede speaks only in its local
  // voice (Kokoro, voice-service/); with none set up, or it not answering, a round waits for
  // this answer, is served without the items that work only by ear, and goes
  // on with everything on screen. Nothing is used in its place, and
  // nothing about it is ever shown to the child (docs/DECISIONS.md entry 46).
  const [voiceCanSpeak, setVoiceCanSpeak] = useState<boolean | null>(null)
  useEffect(() => {
    if (!token) { setVoiceCanSpeak(false); return }
    let live = true
    voiceSpeaks(token).then((ok) => { if (live) setVoiceCanSpeak(ok) })
    return () => { live = false }
  }, [token])
  const roundsSpeak = ttsEnabled && voiceCanSpeak === true
  // Read when a turn ends: with no voice, the pad Bede invited opens at once.
  // Without this, whether it did depended on whether the turn's last piece
  // was still queued when the turn ended (it waited CANVAS_SPEECH_GRACE_MS
  // otherwise), which the sentence-whole chunking (2026-12-02) changes.
  const voiceCanSpeakRef = useRef(voiceCanSpeak)
  useEffect(() => { voiceCanSpeakRef.current = voiceCanSpeak }, [voiceCanSpeak])
  const roundCanSpeak = !ttsEnabled ? false : voiceCanSpeak

  // Wraps the local toggle to also persist the child's choice server-side,
  // so it's remembered next session (see api.ts's updateVoiceNarrationPreference).
  const toggleTTS = useCallback(() => {
    const newValue = !ttsEnabled
    toggleTTSLocal()
    if (sessionConfig) {
      setSessionConfig({ ...sessionConfig, voice_narration_enabled: newValue })
      if (token) {
        updateVoiceNarrationPreference(token, sessionConfig.student_name, newValue).catch(() => {
          // Best-effort — a failed save shouldn't interrupt the session the
          // child is already in; it just won't be remembered next time.
        })
      }
    }
  }, [ttsEnabled, toggleTTSLocal, sessionConfig, setSessionConfig, token])

  // ── Speech recognition: child speaks instead of typing ──────────────────
  // Records raw PCM locally and streams it to the server for chunked
  // Whisper transcription over SSE (see useHybridVoiceInput.ts) — no
  // browser-native SpeechRecognition involved, so there's no dependency on
  // a given browser/OS shipping a working (or any) speech engine.
  //
  // language must follow the session's own locale (i18n.language), not the
  // 'en-US' default — a Spanish session transcribed as English produces
  // garbled transcripts regardless of how well the rest of the UI is
  // translated. Propagates through to the server's Whisper language hint.
  const { isListening, isMicLive, isTranscribing, interim, isSupported: sttSupported, start, startHold, release, stop: stopListening, micError, clearMicError, prewarm, cancelPrewarm } = useHybridVoiceInput({
    token,
    language: i18n.language === 'es' ? 'es-MX' : 'en-US',
    // Continuous mode has no explicit release — this is what ends its turns.
    // Deliberately tied to isContinuous rather than always on: in hold-to-talk
    // the child's own finger is the endpoint, and silence detection there
    // would cut them off mid-hold. See utils/endpointing.ts.
    endpointOnSilence: isContinuous,
    // Silence is not a failure — see the hook's own comment on why it must
    // not route through micError. It is only worth acting on when it
    // REPEATS, which means the child has gone rather than paused.
    onSilentTimeout: () => {
      consecutiveSilentTurnsRef.current += 1
      logDebug(`continuous voice: silent turn ${consecutiveSilentTurnsRef.current}/${MAX_CONSECUTIVE_SILENT_TURNS}`)
      if (consecutiveSilentTurnsRef.current < MAX_CONSECUTIVE_SILENT_TURNS) return
      consecutiveSilentTurnsRef.current = 0
      setVoiceMode('hold')
      addToolMessage('error', `⚠️ ${t('chat.voiceModeStoodDown')}`)
    },
    // A walkie-talkie release used to send the moment a transcript was
    // final — now it's held for review instead (see pendingVoiceTranscript
    // above): the child can see exactly what was heard and Send or Cancel
    // rather than it going to Bede sight-unseen. Continuous "Voice on" mode
    // is the one exception — the whole point is hands-free, so it sends
    // straight through (via sendRef, see above) instead of waiting for a
    // review tap that would defeat the purpose.
    onFinal: (transcript) => {
      if (isContinuous) {
        logDebug(`continuous voice onFinal — auto-sending chars=${transcript.length}`)
        consecutiveVoiceFailuresRef.current = 0
        // The child is demonstrably here — a run of silent turns before this
        // was pauses, not absence.
        consecutiveSilentTurnsRef.current = 0
        sendRef.current(transcript)
      } else {
        setPendingVoiceTranscript(transcript)
      }
    },
  })

  // Surface the one mic failure that used to be completely silent: a denied
  // or unavailable microphone left the press-and-hold button just... doing
  // nothing, with no error anywhere. Reuses the same chat-message error
  // pattern as consumeTurnStream's stream errors below, so it reads like a
  // normal part of the conversation rather than a separate alert overlay.
  // In continuous mode this also feeds the circuit breaker: a denied
  // permission falls back to hold-to-talk immediately (no amount of
  // retrying will fix a blocked permission), and MAX_CONSECUTIVE_VOICE_FAILURES
  // other failures in a row does the same, rather than continuing to
  // auto-restart into the same failure indefinitely.
  useEffect(() => {
    if (!micError) return
    const micErrorKey =
      micError === 'permission-denied' ? 'chat.micPermissionDenied'
      : micError === 'no-speech-heard' ? 'chat.micNoSpeechHeard'
      : micError === 'network' ? 'chat.micNetworkUnavailable'
      : micError === 'mic-not-ready' ? 'chat.micNotReady'
      : 'chat.micUnavailable'
    const content = `⚠️ ${t(micErrorKey)}`
    // Whatever is wrong with the mic is usually still wrong on the next
    // press, so an unguarded addToolMessage stacks the same warning card
    // again and again — a real trace had a dropped connection produce one
    // identical card per attempt, burying the lesson under its own error
    // message. Only an IMMEDIATE repeat is suppressed: once Bede or the
    // child has said anything since, the same warning is new information
    // again rather than a duplicate. Read live from the store (not the
    // `displayMessages` closure) so it reflects anything this same render
    // pass added, and skipping the always-present empty streaming slot.
    const lastSaid = [...useSessionStore.getState().displayMessages]
      .reverse()
      .find((m) => m.id !== 'streaming-response' || m.content)
    if (lastSaid?.content !== content) addToolMessage('error', content)
    clearMicError()
    if (!isContinuous) return
    consecutiveVoiceFailuresRef.current += 1
    if (micError === 'permission-denied' || consecutiveVoiceFailuresRef.current >= MAX_CONSECUTIVE_VOICE_FAILURES) {
      consecutiveVoiceFailuresRef.current = 0
      setVoiceMode('hold')
      addToolMessage('error', `⚠️ ${t('chat.voiceModeFallbackMessage')}`)
    }
  }, [micError, clearMicError, addToolMessage, t, isContinuous, setVoiceMode])

  // Publish the voice half of "is this session busy" to the store, so
  // AppShell's inactivity logout can tell a child listening to a passage
  // apart from an abandoned tab. It already sees isStreaming; these three
  // live only here. See utils/idleTimeout.ts for why that distinction
  // matters enough to thread a flag upward for.
  useEffect(() => {
    setVoiceActive(isSpeaking || isListening || isTranscribing)
  }, [isSpeaking, isListening, isTranscribing, setVoiceActive])
  // Never leave the flag stuck true if this component unmounts mid-turn —
  // a latched "busy" would disable the inactivity logout for the rest of
  // the session, which is the failure mode that matters here.
  useEffect(() => () => setVoiceActive(false), [setVoiceActive])

  // Word-level diff of the live interim transcript, called unconditionally
  // (rules of hooks) even though it's only rendered while isListening &&
  // interim below — lets the transcript bubble fade in just the newly-heard
  // tail on each tick instead of replacing the whole line, matching how
  // Claude/Gemini's voice UIs settle words in progressively.
  const transcriptWords = useTranscriptWords(interim)

  // ── Press-and-hold (walkie-talkie) mic — the ONE control for voice input ──
  // A single button: press and hold to talk, release to send. No mode
  // toggle, no tap-to-speak alternative — one button, one gesture, one
  // mental model (same pattern as WhatsApp voice messages and Claude's
  // mobile push-to-talk). A single native recognition session stays open for
  // the whole hold (see useHybridVoiceInput.startHold/release), so natural
  // pauses don't end the turn. Crucially, the mic is NEVER restarted by a
  // timer or effect: only an explicit press starts it and only an explicit
  // release (or the inverse guard below, when Bede starts a turn) stops it.
  // That's the whole point — the earlier "voice mode" auto-restarted the mic
  // on a timer after every turn, which re-ran the timing-fragile listen
  // heuristics endlessly and bred recurring audio bugs.
  // Tracks an active press so pointerup/pointerleave only release a hold we
  // actually started (a stray pointerleave with no prior press is a no-op).
  const holdingRef = useRef(false)

  const holdStart = (e: React.PointerEvent) => {
    if (isStreaming || breakActive || isTranscribing) {
      logDebug(`holdStart type=${e.type} BLOCKED isStreaming=${isStreaming} breakActive=${breakActive} isTranscribing=${isTranscribing}`)
      return
    }
    logDebug(`holdStart type=${e.type} isSpeaking=${isSpeaking}`)
    e.preventDefault()
    // Interrupt Bede the instant the child presses the mic — deliberately
    // BEFORE anything else below. Pressing to talk while Bede is still
    // speaking is the whole point of a press-and-hold control (a real
    // walkie-talkie cuts the other party off the moment you key up); Bede
    // isn't owed the last word. Synchronous, not awaited, so isSpeaking
    // flips false in the same render pass startHold()'s isListening=true
    // lands in — see the (now-removed) guard effect this replaces, which
    // used to stopListening() a press-triggered session a tick later
    // because isSpeaking briefly overlapped isListening.
    stopSpeech()
    // Pressing again while a previous recording is still awaiting review
    // discards it and starts fresh — the natural "never mind, let me
    // re-record" gesture, no separate Cancel tap required first.
    setPendingVoiceTranscript(null)
    // Dismiss any open on-screen keyboard before starting to listen. If the
    // child tapped into the text box earlier and then switches to voice
    // without tapping away first, the keyboard on iOS Safari stays open for
    // the whole hold: it eats a large slice of the viewport, so Bede's next
    // reply renders partly underneath the input bar (reads as "cut off"),
    // and its own close/reopen animation can shift the mic button's layout
    // mid-gesture. Voice input never needs the keyboard, so clear focus from
    // whatever's currently focused (if anything) up front.
    dismissKeyboard()
    holdingRef.current = true
    startHold()
  }

  const holdEnd = (e: React.PointerEvent) => {
    if (!holdingRef.current) return
    logDebug(`holdEnd type=${e.type}`)
    holdingRef.current = false
    release()
  }

  // Pointer wiring for the hold gesture, with pointer capture — see
  // utils/holdGesture.ts. This is what stops a finger drifting a few pixels
  // off the button from ending the recording mid-sentence, which was the
  // real cause of "the voice button is unreliable" on a tablet.
  //
  // The state box lives in a ref so one continuous gesture is tracked
  // across the re-renders that startHold() itself triggers (isListening
  // flips, the button restyles); rebuilding it per render would reset
  // `active`/`captured` mid-hold. holdStart/holdEnd are read through refs
  // for the same reason — the handlers are built once and must not close
  // over a stale render's copies.
  const holdGestureStateRef = useRef({ active: false, captured: false })
  const holdStartRef = useRef(holdStart)
  const holdEndRef = useRef(holdEnd)
  holdStartRef.current = (e) => { childIsBack(); holdStart(e) }
  holdEndRef.current = holdEnd
  const holdHandlersRef = useRef<ReturnType<typeof createHoldHandlers> | null>(null)
  if (holdHandlersRef.current === null) {
    holdHandlersRef.current = createHoldHandlers(
      {
        onStart: (e) => holdStartRef.current(e),
        onEnd: (e) => holdEndRef.current(e),
      },
      holdGestureStateRef.current,
    )
  }
  const holdHandlers = holdHandlersRef.current

  // It's genuinely the child's turn (nothing streaming, speaking,
  // transcribing, listening, or on break) — show a clear "press and hold to
  // talk" cue instead of auto-listening.
  const micStatus = micStatusFor(isListening, isMicLive)
  const awaitingChildTurn = !isStreaming && !isSpeaking && !isListening && !isTranscribing && !breakActive

  // Open the microphone BEFORE the child presses hold-to-talk, not at the
  // press — see useVoiceRecorder.ts's own prewarm() comment for why a cold
  // getUserMedia() call issued synchronously at press-time (holdStart ->
  // startHold -> recorder.startRecording()) already fires as early as a
  // press-time call can, and so cannot by itself close the gap between "the
  // child starts talking" and "the mic is actually capturing." A real debug
  // trace showed transcripts missing their first few words for exactly this
  // reason. Skipped entirely in continuous "Voice on" mode — that mode's own
  // effect above already calls start() (full recording, not just an opened
  // stream) the instant awaitingChildTurn is true, so there's no waiting-for-
  // a-press window here to prewarm during.
  //
  // prewarm()/cancelPrewarm() are read via refs rather than the effect's own
  // dependency array: both are recreated on every render of
  // useHybridVoiceInput (their own getStream dependency isn't referentially
  // stable), so depending on them directly would re-run this effect's
  // cleanup+body — reopening and reclosing the mic — on every render while
  // still mid-turn, unlike the continuous-mode effect above (which has no
  // cleanup to repeat).
  const prewarmRef = useRef(prewarm)
  const cancelPrewarmRef = useRef(cancelPrewarm)
  useEffect(() => {
    prewarmRef.current = prewarm
    cancelPrewarmRef.current = cancelPrewarm
  })
  useEffect(() => {
    if (isContinuous || !sttSupported || !awaitingChildTurn) return
    if (showCanvas || invitedCanvas.waiting || showMapPractice || practiceOpen || uploadingNarration || pendingVoiceTranscript) return
    // No open microphone through a pause, however long, nor after Resume
    // until the child acts: the mic opens when they press it.
    if (lessonPaused || waitingForChild) return
    prewarmRef.current()
    // Cleanup fires the instant awaitingChildTurn (or one of the other
    // guards) goes false again — either the child pressed
    // (recorder.startRecording() has already, synchronously, claimed the
    // prewarmed stream by the time this runs, so cancelPrewarm() here is a
    // safe no-op) or the turn ended some other way without a press (a real
    // prewarmed stream that genuinely needs releasing).
    return () => cancelPrewarmRef.current()
  }, [isContinuous, sttSupported, awaitingChildTurn, showCanvas, invitedCanvas.waiting, showMapPractice, practiceOpen, uploadingNarration, pendingVoiceTranscript, lessonPaused, waitingForChild])

  // Track which subjects have already received their opening message
  const openerFiredRef = useRef(new Set<string>())

  // A change of learner or session while this screen stays up also ends the
  // turn in flight, and lets the new session have its own opening message.
  const turnOwner = turnOwnerKey()
  const turnOwnerRef = useRef(turnOwner)
  useEffect(() => {
    if (turnOwnerRef.current === turnOwner) return
    turnOwnerRef.current = turnOwner
    abortRef.current?.abort()
    openerFiredRef.current.clear()
    // The turn just cut off no longer clears these itself (it is not this
    // session's turn any more), and a stale "replying" mark would block the
    // new session's opening message.
    advanceSubjectRef.current = false
    advanceTargetRef.current = undefined
    setStreaming(false)
    setLessonPaused(false)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [turnOwner])

  const clearInactivityTimer = useCallback(() => {
    if (inactivityTimerRef.current) clearTimeout(inactivityTimerRef.current)
    inactivityTimerRef.current = null
  }, [])

  // Shared by sendOpener/send/sendContinue below — each just sets up the
  // request differently (history, message text, whether a user bubble gets
  // added), then hands the resulting stream here. Bede speaks the turn
  // WHILE it streams (useTextToSpeech's openSpeechStream, owner direction
  // 2026-11-30): the text, then each card's words, in order, a clause or a
  // sentence at a time, so the first sound comes after the reply's first
  // clause instead of its last word. The pieces still play back to back, the
  // next one fetched while the current one plays.
  const consumeTurnStream = useCallback(async (stream: ReturnType<typeof streamTutorChat>) => {
    invitedCanvas.cancel()
    // Every segment the turn speaks, kept only to tell the canvas whether
    // this turn is being read aloud.
    const speechSegments: string[] = []
    let pendingText = ''
    // Everything this turn has already said (text + rendered cards) — the
    // duplicate-suppression reference for isDuplicateUtterance below.
    let turnText = ''
    // A turn that opened a phonics round is not read aloud at its end: the
    // round speaks on the device, and Bede's voice must not talk over it.
    let openedPracticeRound = false
    // Pictures this turn has already rendered. The server is the real fix
    // for repeated cards (see homeschool-api's shown_aid_ids); this is the
    // same guarantee restated where the rendering happens, since `tool`
    // chunks have had isDuplicateUtterance since the beginning and
    // `visual_aid` chunks never had anything.
    //
    // Per TURN, exactly like the server's, and for the same reason: picture
    // study is look → put away → narrate, so re-showing a picture in a
    // LATER turn is the method working, not a repeat to suppress.
    const shownAidIds = new Set<string>()
    // Whose turn this is. Once the session in the store is a different one
    // (a logout, another learner), this turn writes nothing more: its reply,
    // its error and its "finished" mark belong to a session that has gone.
    const owner = turnOwnerKey()
    const mine = () => turnOwnerKey() === owner
    // This turn's speech. Opened after the turn's own stopSpeech() (in
    // send/sendOpener/sendContinue), so it belongs to this turn alone: a
    // barge-in, muting, or the next turn's stopSpeech() ends it, and nothing
    // this turn pushes afterwards is spoken.
    let voice: SpeechStream | null = ttsEnabled ? openSpeechStream() : null
    const flush = () => {
      if (pendingText.trim()) speechSegments.push(pendingText)
      pendingText = ''
    }
    try {
      for await (const chunk of stream) {
        if (!mine()) return
        if (chunk.type === 'text' && chunk.content) {
          appendAssistantChunk(chunk.content)
          pendingText += chunk.content
          turnText += chunk.content
          voice?.push(chunk.content)
        } else if (chunk.type === 'tool' && chunk.content) {
          flush()
          // Side effects (opening the canvas) still fire even for a card we
          // suppress — only the duplicated words are dropped, not the action.
          if (chunk.tool === 'invite_handwriting') invitedCanvas.invite()
          if (chunk.tool === 'invite_map_practice') setShowMapPractice(true)
          if (chunk.tool === 'invite_logic_practice') {
            openedPracticeRound = true
            setShowLogic(true)
          }
          if (chunk.tool === 'invite_music_practice') {
            openedPracticeRound = true
            setShowMusic(true)
          }
          if (chunk.tool === 'invite_instrument_practice') {
            openedPracticeRound = true
            setShowInstrument(true)
          }
          if (chunk.tool === 'invite_ear_training') {
            openedPracticeRound = true
            setShowEar(true)
          }
          if (chunk.tool === 'invite_practice' && chunk.area === 'phonics') {
            openedPracticeRound = true
            setShowPhonics(true)
          }
          if (chunk.tool === 'invite_practice' && chunk.area === 'math') {
            openedPracticeRound = true
            setShowMath(true)
          }
          if (chunk.tool === 'invite_practice' && chunk.area === 'handwriting') {
            openedPracticeRound = true
            setShowHandwriting(true)
          }
          if (chunk.tool === 'invite_classical_practice' && (chunk.language === 'latin' || chunk.language === 'greek')) {
            openedPracticeRound = true
            setClassicalLanguage(chunk.language)
          }
          if (openedPracticeRound && voice) {
            // The round speaks on its own, and Bede's voice must not talk
            // over it: this turn stops speaking now and says nothing more.
            voice = null
            stopSpeech()
          }
          // The Essay Studio card is how the student opens the studio, so it
          // is always shown, even when the turn already said the same words.
          if (chunk.tool !== 'invite_essay_studio' && chunk.tool !== 'invite_orators_studio'
            && isDuplicateUtterance(chunk.content, turnText)) {
            // The turn already said this — don't render or speak it twice.
            continue
          }
          addToolMessage(
            chunk.tool ?? 'tool', chunk.content,
            chunk.tool === 'invite_essay_studio'
              ? { prompt: chunk.essay_prompt ?? '', exercise: chunk.exercise ?? null }
              : undefined,
          )
          speechSegments.push(chunk.content)
          voice?.push(` ${chunk.content} `)
          turnText += ' ' + chunk.content
        } else if (chunk.type === PAUSE_CHUNK_TYPE) {
          // The child asked to pause. Bede's one-line acknowledgment (the
          // text just before this) is still spoken; after that, nothing
          // Bede-initiated happens until the child comes back.
          setLessonPaused(true)
        } else if (chunk.type === 'assessment') {
          // Silent server-side narration score — no UI change for child
        } else if (chunk.type === 'visual_aid' && chunk.visualAid) {
          if (shownAidIds.has(chunk.visualAid.id)) continue
          shownAidIds.add(chunk.visualAid.id)
          addVisualAidMessage(chunk.visualAid)
        } else if (chunk.type === 'subject_complete') {
          flush()
          addToolMessage('subject_complete', chunk.content ?? t('chat.nextSubjectFallback'))
          speechSegments.push(chunk.content ?? '')
          voice?.push(` ${chunk.content ?? ''} `)
          advanceSubjectRef.current = true
          advanceTargetRef.current = chunk.next_subject
        } else if (chunk.type === 'done') {
          break
        }
      }
      flush()
      const willSpeak = ttsEnabled && voiceCanSpeakRef.current !== false && speechSegments.length > 0 && mine() && !openedPracticeRound
      // The rest of the last sentence: everything else is already queued.
      if (mine()) voice?.end()
      voice = null
      if (mine()) invitedCanvas.turnEnded(willSpeak)
    } catch (err: unknown) {
      if (mine() && err instanceof Error && err.name !== 'AbortError') {
        // A dropped connection reaches here as Safari's "Load failed" or
        // Chrome's "Failed to fetch" — browser-internal wording a child
        // cannot act on, and which reads as though Bede itself broke. By
        // this point api.ts has already retried it (see TUTOR_MAX_ATTEMPTS),
        // so this is a connection that stayed down, and the useful thing to
        // say is what to do next. Same distinction the mic already draws
        // with chat.micNetworkUnavailable.
        // A parent has one quick step left in Parent Setup. Said plainly and
        // without legal wording: a child can act on "ask a parent", not on
        // the reason behind it.
        addToolMessage(
          'error',
          err instanceof ParentalConsentRequiredError
            ? `⚠️ ${t('chat.parentStepNeeded')}`
            : `⚠️ ${readerFacingError(err, t('chat.turnNetworkFailed'))}`,
        )
      }
    } finally {
      // A turn that failed or was cut short speaks what it already showed;
      // a turn whose session has gone (a logout, another learner) stops.
      if (voice) {
        if (mine()) voice.end()
        else stopSpeech()
      }
      if (mine()) {
        // A turn that failed or was cut short still opens the pad it invited.
        invitedCanvas.turnEnded(false)
        finalizeAssistantMessage()
        setStreaming(false)
      }
      // advanceSubjectRef, if set, is picked up by the turn-completion effect
      // below once streaming AND any queued speech have both finished.
    }
  }, [appendAssistantChunk, addToolMessage, addVisualAidMessage, finalizeAssistantMessage, setStreaming, openSpeechStream, stopSpeech, t, ttsEnabled, invitedCanvas, setLessonPaused])

  // sendOpener reads live store state to avoid stale-closure issues during streaming
  const sendOpener = useCallback(async () => {
    const state = useSessionStore.getState()
    if (state.isStreaming || !state.token || !state.sessionConfig) return

    // Cuts off any speech still playing/queued from the PREVIOUS subject
    // before this one starts. isStreaming above guards against overlapping
    // FETCHES, but speak() below isn't awaited by the turn that queued it —
    // isStreaming goes back to false as soon as the stream finishes reading,
    // well before its queued audio has actually finished playing — so
    // without this, a subject switch can leave the old subject's narration
    // playing (or queued right behind) the new subject's opener.
    stopSpeech()
    stopListening()

    state.startAssistantStream()
    abortRef.current?.abort()
    abortRef.current = new AbortController()

    const stream = streamTutorChat(
      state.token,
      state.sessionConfig,
      state.currentSubject,
      [],          // no prior history — clean slate for each subject opener
      '[START]',
      abortRef.current.signal,
      undefined,
      state.timeOfDay,
      state.localDate,
      state.sessionId,
      remainingSecsRef.current,
      previousSubjectOf(state),
    )
    await consumeTurnStream(stream)
  }, [consumeTurnStream, stopSpeech, stopListening])

  // A turn the child's own words do not start ([CONTINUE]), so it adds no
  // user bubble.
  const sendSilentTurn = useCallback(async (sentinel: string) => {
    const state = useSessionStore.getState()
    if (state.isStreaming || !state.token || !state.sessionConfig) return
    stopSpeech()
    stopListening()

    const apiHistory = getApiMessages(state.displayMessages, state.subjectStart)
    state.startAssistantStream()
    abortRef.current?.abort()
    abortRef.current = new AbortController()

    const stream = streamTutorChat(
      state.token,
      state.sessionConfig,
      state.currentSubject,
      apiHistory,
      sentinel,
      abortRef.current.signal,
      undefined,
      state.timeOfDay,
      state.localDate,
      state.sessionId,
      remainingSecsRef.current,
      previousSubjectOf(state),
    )
    await consumeTurnStream(stream)
  }, [consumeTurnStream, stopSpeech, stopListening])

  // Fires after the child has gone quiet for INACTIVITY_TIMEOUT_MS following
  // Bede's last turn — sends the [CONTINUE] sentinel (see ai_service.py's
  // rule 11) so Bede gently picks the thread back up instead of the session
  // just sitting in dead air until the child happens to speak or type.
  // Silent by design, same as the opener: no user bubble, no mention of the
  // pause on Bede's end either (that's the backend's job).
  const sendContinue = useCallback(async () => {
    const state = useSessionStore.getState()
    if (state.isStreaming || !state.token || !state.sessionConfig) return
    // The child asked to pause: Bede waits for them, however long.
    if (lessonPausedRef.current) return
    // Don't interrupt a child who's mid-drawing, has a drawing ready to
    // send, is uploading narration, or has unsent text sitting in the box —
    // the whole point is to fire only once they've genuinely gone quiet.
    if (showCanvas || invitedCanvas.waiting || showMapPractice || practiceOpen || practiceOpenRef.current || pendingDrawing || uploadingNarration || inputRef.current.trim()) return
    if (consecutiveContinuesRef.current >= MAX_CONSECUTIVE_CONTINUES) return
    consecutiveContinuesRef.current += 1
    await sendSilentTurn('[CONTINUE]')
  }, [sendSilentTurn, showCanvas, invitedCanvas.waiting, showMapPractice, practiceOpen, pendingDrawing, uploadingNarration])


  // Fire opener once per subject — when subject changes and session is ready
  useEffect(() => {
    if (!sessionConfig || !token) return
    if (openerFiredRef.current.has(currentSubject)) return
    openerFiredRef.current.add(currentSubject)
    consecutiveContinuesRef.current = 0  // fresh subject, fresh idle-continue budget
    // A new subject opens only by the child's choice or Bede's own
    // suggestion, and a pause blocks the second, so this is the child
    // moving on: the pause ends.
    setLessonPaused(false)
    sendOpener()
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentSubject, !!sessionConfig, !!token, turnOwner])

  // The live interim transcript, the "transcribing…" indicator, and the
  // voice-review confirm/cancel card (below) are all rendered inside this
  // scroll container but aren't part of displayMessages — a real reported
  // gap: pressing and holding the mic could leave the transcript rendering
  // below the fold with nothing to bring it into view, since this effect
  // previously only reacted to new messages. Reacting to the voice-flow
  // state directly means the view follows what the child is actually
  // seeing happen (their own words appearing) the same way it already
  // follows Bede's replies.
  //
  // While Bede is streaming the effect fires on every chunk, and starting a
  // fresh smooth animation each time keeps the view chasing the text (and
  // the browser busy). Jump instead while streaming; animate otherwise.
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: isStreaming ? 'auto' : 'smooth' })
  }, [displayMessages, isListening, interim, isTranscribing, pendingVoiceTranscript, isStreaming])

  const handleDrawingSubmit = (imageDataUrl: string) => {
    setPendingDrawing(imageDataUrl)
    setShowCanvas(false)
  }
  const handleDrawingCancel = () => setShowCanvas(false)

  // Reads a file on this device, has the server pull out its text (nothing
  // is stored), and adds that text to the input box for the child to check
  // before sending. Shared by the narration-file button and the photo
  // button's PDF path. Throws with a translated message on failure.
  const readFileIntoInput = async (file: File): Promise<void> => {
    if (!token) throw new Error(t('chat.couldNotReadFile'))
    setUploadingNarration(true)
    try {
      const dataUrl = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(reader.result as string)
        reader.onerror = () => reject(new Error(t('chat.couldNotReadFile')))
        reader.readAsDataURL(file)
      })
      const text = await extractNarrationText(token, file.name, dataUrl.slice(dataUrl.indexOf(',') + 1))
      setInput((prev) => (prev.trim() ? prev + '\n' + text : text))
    } finally {
      setUploadingNarration(false)
    }
  }

  // The photo button also takes a PDF: its text goes into the box, the same
  // as a narration file.
  const handleLessonPhoto = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    setPhotoError('')
    if (file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf')) {
      if (file.size > 5 * 1024 * 1024) { setPhotoError(t('chat.pdfTooLarge')); return }
      if (!token) { setPhotoError(t('chat.pdfNeedsLesson')); return }
      try {
        await readFileIntoInput(file)
        setPendingPdfName(file.name)
      } catch { setPhotoError(t('chat.pdfCouldNotRead')) }
      return
    }
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 5 * 1024 * 1024) {
      setPhotoError(t('chat.photoTooLarge'))
      return
    }
    const reader = new FileReader()
    reader.onerror = () => setPhotoError(t('chat.photoCouldNotOpen'))
    reader.onload = () => {
      if (typeof reader.result === 'string' && reader.result.startsWith('data:image/')) setPendingDrawing(reader.result)
      else setPhotoError(t('chat.photoCouldNotOpen'))
    }
    reader.readAsDataURL(file)
  }

  const send = useCallback(async (overrideMsg?: string) => {
    // overrideMsg lets voice mode's onFinal send a transcript directly,
    // without a setInput()-then-read round trip through React state.
    const msg = (overrideMsg ?? input).trim()
    if ((!msg && !pendingDrawing) || isStreaming || !token || !sessionConfig) return

    // Longer than the server accepts (TutorRequest.child_message). Sent, it
    // came back refused and reached the child as "we lost the connection",
    // which is untrue and invites resending the same message forever. Keep
    // the words in the box, say plainly what to do, and send nothing. Covers
    // a long voice transcript too, which arrives as overrideMsg.
    if ((pendingDrawing ? `${msg} [✏️ Drawing]` : msg).length > MAX_CHILD_MESSAGE_CHARS) {
      setInput(msg)
      addToolMessage('error', `⚠️ ${t('chat.messageTooLong', { max: MAX_CHILD_MESSAGE_CHARS })}`)
      return
    }

    stopSpeech()      // stop any ongoing speech when child replies
    stopListening()
    setInput('')
    setPendingPdfName(null)
    consecutiveContinuesRef.current = 0  // a real response — the idle-continue cap starts fresh
    // Sending anything ends a pause. If the message is itself a request to
    // pause, the server's `pause` chunk sets it again.
    childIsBack()

    // Append drawing indicator to message if a drawing is pending
    const fullMsg = pendingDrawing ? msg + (msg ? ' ' : '') + '[✏️ Drawing]' : msg
    const drawingToSend = pendingDrawing
    setPendingDrawing(null)

    // Snapshot current-subject history BEFORE addUserMessage mutates displayMessages
    const apiHistory = getApiMessages(displayMessages, subjectStart)
    addUserMessage(fullMsg)

    abortRef.current?.abort()
    abortRef.current = new AbortController()

    const stream = streamTutorChat(
      token,
      sessionConfig,
      currentSubject,
      apiHistory,
      fullMsg,
      abortRef.current.signal,
      drawingToSend,
      timeOfDay,
      localDate,
      sessionId,
      remainingSecsRef.current,
      previousSubjectOf(useSessionStore.getState()),
    )
    await consumeTurnStream(stream)
  }, [
    input, pendingDrawing, isStreaming, token, sessionConfig, currentSubject, subjectStart, displayMessages,
    timeOfDay, localDate, sessionId, addUserMessage, addToolMessage, t, stopSpeech, stopListening, consumeTurnStream,
    childIsBack,
  ])

  // Keeps sendRef (declared above useHybridVoiceInput, before send() exists)
  // pointing at the current send() on every render — no dependency array,
  // deliberately: this must never go stale the way a memoized effect could.
  useEffect(() => {
    sendRef.current = send
  })

  // Voice review: the child presses Send on the transcript they were just
  // shown, or Cancel to discard it — nothing reaches Bede without one of
  // these (see pendingVoiceTranscript / the useHybridVoiceInput onFinal above).
  const confirmVoiceTranscript = useCallback(() => {
    if (!pendingVoiceTranscript?.trim()) return
    logDebug(`voice review CONFIRMED chars=${pendingVoiceTranscript.length}`)
    const text = pendingVoiceTranscript
    setPendingVoiceTranscript(null)
    send(text)
  }, [pendingVoiceTranscript, send])

  const cancelVoiceTranscript = useCallback(() => {
    logDebug(`voice review CANCELLED chars=${pendingVoiceTranscript?.length ?? 0}`)
    setPendingVoiceTranscript(null)
  }, [pendingVoiceTranscript])

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      send()
    }
  }

  // Detects the moment a turn fully ends — the stream has finished AND (if TTS
  // is going to speak the reply) Bede's own voice has stopped playing — to
  // drive subject transitions and the silence timer. It deliberately does NOT
  // restart the mic: an earlier "voice mode" auto-restarted listening here on
  // every turn, and re-running the timing-fragile listen heuristics endlessly
  // bred recurring audio bugs (see the press-and-hold note above). Keyed off
  // BOTH isStreaming and isSpeaking transitioning together rather than either
  // alone, since whether TTS actually queues audio for a given turn (empty
  // response, TTS off/unsupported, or nothing configured) isn't known in
  // advance — this way it never has to guess when the turn is truly over.
  useEffect(() => {
    const turnActiveNow = isStreaming || isSpeaking
    if (turnActiveNow) {
      turnActiveRef.current = true
      // A new turn starting (the child responded, or Bede is already
      // mid-reply) means the previous silence is over — the timer armed
      // below no longer applies.
      clearInactivityTimer()
      return
    }
    if (turnActiveRef.current) {
      turnActiveRef.current = false
      // Subject transitions used to fire on a flat 2.5s timeout regardless of
      // how long Bede's spoken transition line actually took — long lines got
      // cut off mid-sentence, short ones (or TTS off) left a dead pause. Now
      // that we know the turn (streaming + any speech) has truly finished,
      // switch after one short settling beat instead of guessing.
      if (advanceSubjectRef.current && !lessonPausedRef.current) {
        advanceSubjectRef.current = false
        const target = advanceTargetRef.current
        advanceTargetRef.current = undefined
        setTimeout(() => nextSubject(target), 1200)
        return  // sendOpener is about to fire for the new subject — no need to arm a silence timer
      }
      // Paused: no silence timer at all. Bede waits for the child.
      if (lessonPausedRef.current) return
      // The child has gone quiet after Bede's turn — give them a full
      // minute to think, type, speak, or draw before Bede gently picks the
      // thread back up (see sendContinue), rather than either resuming the
      // instant the mic happens to time out or sitting silent forever.
      if (!breakActive) {
        clearInactivityTimer()
        inactivityTimerRef.current = setTimeout(() => {
          sendContinue()
        }, INACTIVITY_TIMEOUT_MS)
      }
    }
  }, [isStreaming, isSpeaking, breakActive, nextSubject, clearInactivityTimer, sendContinue])

  // Continuous "Voice on" mode: once it's genuinely the child's turn (the
  // same awaitingChildTurn signal the hold-to-talk mic's own idle styling
  // uses below), start listening on its own — no press required. Driven
  // entirely by awaitingChildTurn's own state transitions (which already
  // require isStreaming/isSpeaking/isListening/isTranscribing/breakActive to
  // all be settled), never a bare timer — the specific difference from the
  // earlier "voice mode" that auto-restarted on an interval and bred
  // recurring audio bugs (see the press-and-hold comment above).
  // MIN_MS_BETWEEN_AUTO_STARTS is defense-in-depth against a rapid-restart
  // loop even so; MAX_CONSECUTIVE_VOICE_FAILURES (the micError effect above)
  // falls back to hold-to-talk after repeated failures rather than looping
  // silently forever.
  //
  // This call site still never calls release() — it doesn't need to. The
  // turn ends on trailing silence instead (endpointOnSilence, passed to the
  // hook above), so it no longer runs to the 300s HOLD_SAFETY_TIMEOUT_MS
  // ceiling waiting for an end signal that never comes. That was this file's
  // long-standing KNOWN GAP; utils/endpointing.ts closed it, and the 300s
  // ceiling remains underneath purely as the backstop. See
  // docs/VOICE_SETUP.md.
  useEffect(() => {
    if (!isContinuous || !sttSupported) return
    if (!awaitingChildTurn) return
    if (showCanvas || invitedCanvas.waiting || showMapPractice || practiceOpen || uploadingNarration || pendingVoiceTranscript) return
    // Paused, or resumed but the child has not acted yet: the mic stays off
    // until the child taps it.
    if (lessonPaused || waitingForChild) return
    const now = Date.now()
    if (now - lastAutoStartRef.current < MIN_MS_BETWEEN_AUTO_STARTS) return
    lastAutoStartRef.current = now
    logDebug('continuous voice mode — auto-starting listening for the child\'s turn')
    start()
  }, [isContinuous, sttSupported, awaitingChildTurn, showCanvas, invitedCanvas.waiting, showMapPractice, practiceOpen, uploadingNarration, pendingVoiceTranscript, start, lessonPaused, waitingForChild])

  // The Pause button. Stops Bede at once, with no words needed: his voice
  // (the shared audio element is paused and every queued or still-loading
  // piece is dropped, so nothing stale plays later; useTextToSpeech's
  // stop()), any reply still arriving, and a mic that is listening or
  // getting ready. Everything Bede-initiated stays off until the child acts.
  const pauseLesson = useCallback(() => {
    logDebug('lesson paused by the Pause button')
    setLessonPaused(true)
    clearInactivityTimer()
    advanceSubjectRef.current = false
    advanceTargetRef.current = undefined
    stopSpeech()
    stopListening()
    cancelPrewarmRef.current()
    if (useSessionStore.getState().isStreaming) abortRef.current?.abort()
  }, [setLessonPaused, clearInactivityTimer, stopSpeech, stopListening])

  // Resume, the same button: the lesson is there again exactly as it was,
  // and nothing is sent, spoken or listened for. The next turn starts when
  // the child talks, types or presses the mic. Interrupted audio is not
  // replayed. The idle [CONTINUE] timer is not re-armed here; it arms again
  // only after Bede's next reply ends, as it always does.
  const resumeLesson = useCallback(() => {
    logDebug('lesson resumed by the Resume button')
    setLessonPaused(false)
    consecutiveContinuesRef.current = 0
  }, [setLessonPaused])

  // Clear any pending silence timer on unmount so a stray [CONTINUE] never
  // fires into a session the child has already left.
  useEffect(() => clearInactivityTimer, [clearInactivityTimer])

  // A break can end mid-"turn-just-ended" window (the effect above skips
  // re-arming while breakActive is true and doesn't get a second chance
  // once turnActiveRef has already been cleared) — re-arm the silence timer
  // separately once the break itself ends, so it doesn't get silently stuck
  // off until the child notices.
  const prevBreakActiveRef = useRef(breakActive)
  useEffect(() => {
    const breakJustEnded = prevBreakActiveRef.current && !breakActive
    prevBreakActiveRef.current = breakActive
    if (breakJustEnded && !isStreaming && !isSpeaking) {
      clearInactivityTimer()
      inactivityTimerRef.current = setTimeout(() => {
        sendContinue()
      }, INACTIVITY_TIMEOUT_MS)
    }
  }, [breakActive, isStreaming, isSpeaking, clearInactivityTimer, sendContinue])

  // Essay Studio: no silence timer while the student writes (writing is not
  // silence), and a fresh one once they come back to the chat.
  const prevEssayOpenRef = useRef(false)
  useEffect(() => {
    const open = essayDraftId !== null
    const wasOpen = prevEssayOpenRef.current
    prevEssayOpenRef.current = open
    if (open && !wasOpen) clearInactivityTimer()
    if (!open && wasOpen && !isStreaming && !isSpeaking && !breakActive) {
      clearInactivityTimer()
      inactivityTimerRef.current = setTimeout(() => { sendContinue() }, INACTIVITY_TIMEOUT_MS)
    }
  }, [essayDraftId, isStreaming, isSpeaking, breakActive, clearInactivityTimer, sendContinue])

  // Lets a child bring narration written offline with a smart pen/notebook
  // (e.g. inq — its own AI already transcribed the handwriting to a
  // .txt/.pdf) straight into the chat input, same as anything typed or
  // spoken — reads the file client-side, sends it to the backend for text
  // extraction only (nothing is stored), then drops the result into the
  // input box so the child can review or edit it before sending normally.
  const handleNarrationFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    e.target.value = ''  // allow re-selecting the same file next time
    if (!file || !token) return
    try {
      await readFileIntoInput(file)
    } catch (err) {
      addToolMessage('error', `⚠️ ${err instanceof Error ? err.message : t('chat.couldNotReadFile')}`)
    }
  }

  const fontClass = gradeStage === 'K-2' ? 'text-lg' : 'text-base'

  // Stable props for MessageBubble (memoized below), so a streamed chunk
  // re-renders only the bubble whose message changed, not every bubble.
  const openMapPractice = useCallback(() => setShowMapPractice(true), [])
  const openPhonics = useCallback(() => setShowPhonics(true), [])
  const openMath = useCallback(() => setShowMath(true), [])
  const openHandwriting = useCallback(() => setShowHandwriting(true), [])
  const openLogic = useCallback(() => setShowLogic(true), [])
  const openMusic = useCallback(() => setShowMusic(true), [])
  const openInstrument = useCallback(() => setShowInstrument(true), [])
  const openEar = useCallback(() => setShowEar(true), [])
  const openClassical = useCallback((language: ClassicalLanguage) => setClassicalLanguage(language), [])
  const openOrator = useMemo(
    () => (breakActive || isStreaming ? undefined : () => { stopSpeech(); setOratorsStudioOpen(true) }),
    [breakActive, isStreaming, stopSpeech, setOratorsStudioOpen],
  )
  const openEssayDraft = useCallback((id: string) => setEssayDraftId(id), [setEssayDraftId])
  const essayCard = useMemo(
    () => (token && sessionConfig?.student_name ? {
      token, studentName: sessionConfig.student_name, subject: currentSubject,
      timeRemainingSeconds: remainingSecs, disabled: breakActive || isStreaming,
      refreshKey: essayCardRefresh, onOpen: openEssayDraft,
    } : undefined),
    [token, sessionConfig?.student_name, currentSubject, remainingSecs, breakActive, isStreaming, essayCardRefresh, openEssayDraft],
  )
  const bubbleStudentName = displayNameOf(sessionConfig) || t('chat.youFallback')

  return (
    <div className="flex flex-col h-full">
      {role === 'child' && token && sessionConfig && practiceCoachEnabled === true && (
        <PracticeDelivery
          token={token}
          studentName={sessionConfig.student_name}
          busy={isStreaming}
          onAnswer={(prompt, response) => send(`${t('practiceDelivery.questionContext', { prompt })}\n${t('practiceDelivery.answerContext', { response })}`)}
        />
      )}
      {/* Shakespeare recitation, Art & Music's third strand, and Orator's
          Studio in the two lessons it belongs to (grades 3-12; the server
          decides). This row wraps, so it stays reachable at 200% text on a
          phone, where the header's own button can run off the row. */}
      {(currentSubject === 'art_music' || (currentSubject === 'language_arts' && oratorGrade))
        && token && sessionConfig?.student_name && (
        <div className="flex flex-wrap gap-2 border-b border-sage-200 bg-parchment-50 px-4 py-2" data-testid="recitation-entry">
          {currentSubject === 'art_music' && (
            <button
              type="button" disabled={breakActive || isStreaming}
              onClick={() => { stopSpeech(); setShowRecitation(true) }}
              className="inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-navy-300 bg-white px-3 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50 disabled:opacity-50"
            >
              <Drama size={16} aria-hidden="true" /> {t('recitation.open')}
            </button>
          )}
          {oratorGrade && (
            <button
              type="button" disabled={breakActive || isStreaming} data-testid="orator-lesson-entry"
              onClick={() => { stopSpeech(); setOratorsStudioOpen(true) }}
              className="inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-navy-300 bg-white px-3 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50 disabled:opacity-50"
            >
              <Drama size={16} aria-hidden="true" /> {t('oratorsStudio.title')}
            </button>
          )}
        </div>
      )}
      {/* Messages */}
      <div data-chat-messages className={`flex-1 overflow-y-auto px-4 py-4 space-y-3 ${fontClass}`}>
        {displayMessages.map((msg) => (
          <MessageBubble
            key={msg.id} msg={msg} studentName={bubbleStudentName} bubbleClass={bubble.className}
            onOpenMap={openMapPractice} onOpenPhonics={openPhonics} onOpenMath={openMath}
            onOpenHandwriting={openHandwriting}
            onOpenLogic={openLogic}
            onOpenMusic={openMusic}
            onOpenInstrument={openInstrument}
            onOpenEar={openEar}
            onOpenClassical={openClassical}
            onOpenOrator={openOrator}
            essayCard={essayCard}
          />
        ))}
        {isStreaming &&
          displayMessages.find((m) => m.id === 'streaming-response')?.content === '' && (
            <div className="flex items-center gap-2 text-sage-700 text-sm animate-pulse-soft">
              <Loader2 size={14} className="animate-spin" />
              <span>{t('chat.bedeThinking')}</span>
            </div>
          )}
        {/* Interim speech-to-text preview */}
        {isListening && interim && (
          <div className="flex justify-end">
            <div className="max-w-[80%] rounded-2xl px-4 py-3 text-sm leading-[var(--bede-line-height,1.4375rem)] bg-sage-200/60 border border-sage-200">
              {transcriptWords.map(({ text, key, isNew }) => (
                <span
                  key={key}
                  className={isNew ? 'text-gray-400 italic animate-slide-up inline-block mr-1' : 'text-sage-900 font-semibold inline-block mr-1'}
                >
                  {text}
                </span>
              ))}
              <span className="text-sage-400">…</span>
            </div>
          </div>
        )}
        {isTranscribing && (
          <div className="flex justify-end">
            <div className="max-w-[80%] rounded-2xl px-4 py-3 text-sm leading-[var(--bede-line-height,1.4375rem)] bg-sage-200/60 text-sage-800 italic border border-sage-200 animate-pulse-soft flex items-center gap-2">
              <Loader2 size={12} className="animate-spin" /> {t('chat.transcribing')}
            </div>
          </div>
        )}
        {/* Voice review — nothing recorded reaches Bede until this is
            confirmed. Pressing the mic again discards it and re-records
            (see holdStart); Cancel just discards. */}
        {pendingVoiceTranscript !== null && (
          <div className="flex justify-end">
            <div className="max-w-[80%] rounded-2xl px-4 py-3 text-sm leading-[var(--bede-line-height,1.4375rem)] bg-sage-200/60 border-2 border-sage-400 flex flex-col gap-2">
              <span className="text-sage-900">{pendingVoiceTranscript}</span>
              <div className="flex gap-2 justify-end">
                <button
                  onClick={cancelVoiceTranscript}
                  className="px-3 py-1.5 rounded-lg text-xs font-medium text-sage-700 bg-white border border-sage-300 hover:bg-sage-50 transition-colors"
                >
                  {t('chat.voiceReviewCancel')}
                </button>
                <button
                  onClick={confirmVoiceTranscript}
                  className="px-3 py-1.5 rounded-lg text-xs font-medium text-white bg-navy-500 hover:bg-navy-600 transition-colors"
                >
                  {t('chat.voiceReviewSend')}
                </button>
              </div>
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {pendingPdfName && <div className="px-4 py-2 flex gap-2 items-center text-sm"><span className="flex-1">{t('chat.pdfReady', { name: pendingPdfName })}</span><button type="button" onClick={() => { setPendingPdfName(null); setInput('') }} aria-label={t('chat.removePdf')}><X size={14} /></button></div>}
      {photoError && <p role="alert" className="px-4 py-2 text-sm text-red-700">{photoError}</p>}
      {/* Drawing or lesson photo preview */}
      {pendingDrawing && (
        <div className="px-4 pb-2 flex items-center gap-2 bg-parchment-50 border-t border-sage-200 pt-2">
          <img src={pendingDrawing} alt={t('chat.drawingAlt')} className="h-16 w-auto rounded-lg border border-sage-200 shadow-sm" />
          <div className="flex-1 text-xs text-sage-800">{t('chat.drawingReady')}</div>
          <button onClick={() => setPendingDrawing(null)} title={t('chat.removeDrawing')} className="text-gray-500 hover:text-gray-700 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage-400 rounded">
            <X size={14} />
          </button>
        </div>
      )}

      {/* Input bar */}
      {/* On a short screen (landscape phone) the box is kept to a short
          strip: at 200% text its two-line field was 175 px of a 320 px
          screen, which left the conversation 64 px (short:, see
          lessonHeaderLayout.ts). */}
      <div className={CHAT_BAR}>
        {/* Paused: Bede waits for the child. Always mounted so a screen
            reader hears the change; empty and without height otherwise. */}
        <p aria-live="polite" data-testid="paused-notice" className={pausedNoticeClass(lessonPaused && !breakActive)}>
          {lessonPaused && !breakActive ? t('chat.pausedNotice') : ''}
        </p>
        {/* What the mic is doing, in words a child can see at every width:
            "Wait… the mic is getting ready" until it really listens, then
            "Talk now". Always mounted so a screen reader announces the change
            (micStatus.ts). */}
        {sttSupported && (
          <p aria-live="polite" data-testid="mic-status" className={micStatusClass(micStatus)}>
            {micStatus === 'getting-ready' && <><Loader2 size={14} className="inline animate-spin mr-1.5 align-[-2px]" aria-hidden="true" />{t('chat.micGettingReady')}</>}
            {micStatus === 'live' && t(isContinuous ? 'chat.micTalkNow' : 'chat.micHoldListening')}
          </p>
        )}
        <div className={CHAT_ROW} data-testid="chat-input-row">
          {/* Pause / Resume: one labelled button that stops Bede at once
              (voice, reply, mic) and, pressed again, brings the lesson back
              without Bede saying or hearing anything until the child does. */}
          <button
            type="button"
            data-testid="pause-toggle"
            onClick={lessonPaused ? resumeLesson : pauseLesson}
            disabled={breakActive}
            title={lessonPaused ? t('chat.resumeLessonTitle') : t('chat.pauseLessonTitle')}
            className={pauseToggleClass(lessonPaused)}
          >
            {lessonPaused ? <Play size={18} aria-hidden="true" /> : <Pause size={18} aria-hidden="true" />}
            <span>{lessonPaused ? t('chat.resumeLesson') : t('chat.pauseLesson')}</span>
          </button>
          {/* Pen/drawing button */}
          <button
            onClick={() => { invitedCanvas.cancel(); setShowCanvas(true) }}
            disabled={isStreaming || breakActive}
            title={t('chat.drawOrWrite')}
            className={`rounded-lg ${CHAT_TARGET} bg-sage-100 text-sage-700 hover:bg-sage-200 disabled:opacity-40 transition-all hover:scale-110 active:scale-95 flex-shrink-0`}
          >
            <PenLine size={18} />
          </button>

          {/* Session-only lesson photo, sent via existing drawing image transport. */}
          <input ref={photoInputRef} type="file" accept="image/jpeg,image/png,image/webp,application/pdf,.pdf" onChange={handleLessonPhoto} aria-label={t('chat.choosePhotoOrPdf')} className="hidden" />
          <button type="button" onClick={() => photoInputRef.current?.click()} disabled={isStreaming || breakActive} aria-label={t('chat.attachPhotoOrPdf')} title={t('chat.attachPhotoOrPdf')} className={`rounded-lg ${CHAT_TARGET} bg-sage-100 text-sage-700 hover:bg-sage-200 disabled:opacity-40 flex-shrink-0`}><ImagePlus size={18} /></button>

          {/* Upload narration from a smart pen/notebook (e.g. inq) */}
          <input
            ref={narrationFileInputRef}
            type="file"
            accept=".txt,.pdf"
            onChange={handleNarrationFile}
            className="hidden"
          />
          <button
            onClick={() => narrationFileInputRef.current?.click()}
            disabled={isStreaming || breakActive || uploadingNarration}
            title={t('chat.uploadNarration')}
            className={`rounded-lg ${CHAT_TARGET} bg-sage-100 text-sage-700 hover:bg-sage-200 disabled:opacity-40 transition-all hover:scale-110 active:scale-95 flex-shrink-0`}
          >
            {uploadingNarration ? <Loader2 size={18} className="animate-spin" /> : <FileUp size={18} />}
          </button>

          {/* Bede's avatar — a quiet "he's talking" tell, not just the Volume2
              icon's pulse: a small bounce + glow while his voice is actually
              playing, still the moment it stops. Same isSpeaking state the
              Volume2 icon below already uses, so this never drifts out of
              sync with what's actually true. */}
          <img
            src="/bede-icon.webp"
            alt="Bede"
            className={`w-9 h-9 short:hidden ${CHAT_AVATAR_HIDE} rounded-full object-cover shrink-0 transition-transform duration-150 ${
              isSpeaking ? 'animate-bede-talk ring-2 ring-amber-300 shadow-[0_0_10px_rgba(217,180,90,0.6)]' : ''
            }`}
          />

          {/* TTS toggle */}
          {ttsSupported && (
            <button
              onClick={toggleTTS}
              title={ttsEnabled ? t('chat.muteBede') : t('chat.unmuteBede')}
              className={`rounded-lg ${CHAT_TARGET} transition-all hover:scale-110 active:scale-95 flex-shrink-0 ${
                ttsEnabled
                  ? 'bg-sage-100 text-sage-700 hover:bg-sage-200'
                  : 'bg-gray-100 text-gray-400 hover:text-gray-600'
              }`}
            >
              {ttsEnabled ? (
                isSpeaking ? <Volume2 size={18} className="animate-pulse" /> : <Volume2 size={18} />
              ) : (
                <VolumeX size={18} />
              )}
            </button>
          )}

          {/* Hold-to-talk vs. opt-in continuous "Voice on" — see
              useVoiceModePreference.ts. Defaults to hold-to-talk for every
              family; tapping this only switches the PREFERENCE, never
              starts/stops listening itself. */}
          {sttSupported && (
            <button
              onClick={() => setVoiceMode(isContinuous ? 'hold' : 'continuous')}
              title={t('chat.voiceModeToggleTooltip')}
              aria-label={isContinuous ? t('chat.voiceModeContinuous') : t('chat.voiceModeHold')}
              className={`rounded-lg ${CHAT_TARGET} transition-all hover:scale-110 active:scale-95 flex-shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-navy-400 ${
                isContinuous ? 'bg-navy-500 text-white' : 'bg-sage-100 text-sage-700 hover:bg-sage-200'
              }`}
            >
              <Radio size={18} />
            </button>
          )}

          {/* The voice control: hold-to-talk by default — press and hold the
              mic to talk, release to send, pointer handlers (not onClick)
              drive it, and touch-none stops the long-press menu / scroll /
              text selection on tablets. In continuous "Voice on" mode, Bede
              listens on its own between turns (see the auto-start effect
              above) and this button instead just switches back to
              hold-to-talk on a tap — a one-tap escape hatch, never a hold
              gesture while continuous mode is active. Disabled while Bede is
              busy, on a break, or transcribing. */}
          {sttSupported && (
            <button
              {...(isContinuous
                // Paused (or just resumed) in Voice-on mode, a tap on the mic
                // is the child coming back: the pause ends and Voice-on
                // listens again on its own (the auto-start effect).
                ? { onClick: () => (lessonPaused || waitingForChild ? childIsBack() : setVoiceMode('hold')) }
                : holdHandlers)}
              disabled={isStreaming || breakActive || isTranscribing}
              title={
                isTranscribing
                  ? t('chat.transcribing')
                  : isContinuous
                  ? isListening
                    ? t('chat.micContinuousListening')
                    : t('chat.micContinuousWaiting')
                  : isListening
                  ? t(isMicLive ? 'chat.micHoldListening' : 'chat.micGettingReady')
                  : t('chat.micHoldToTalk')
              }
              className={`rounded-lg ${CHAT_TARGET} transition-all hover:scale-110 active:scale-95 flex-shrink-0 touch-none select-none ${
                isListening
                  ? isMicLive
                    ? 'bg-gradient-to-br from-navy-400 to-sage-500 text-white ring-4 ring-sage-200/60 animate-pulse-soft'
                    : MIC_GETTING_READY
                  : lessonPaused
                  // Paused: the mic does not call for the child.
                  ? 'bg-sage-100 text-sage-700 hover:bg-sage-200 disabled:opacity-40'
                  : isContinuous
                  ? 'bg-navy-100 text-navy-600 ring-2 ring-navy-200 animate-pulse-soft'
                  : awaitingChildTurn
                  ? 'bg-sage-500 text-white animate-pulse-soft ring-2 ring-sage-300'
                  : 'bg-sage-100 text-sage-700 hover:bg-sage-200 disabled:opacity-40'
              }`}
            >
              {isTranscribing || (isListening && !isMicLive) ? <Loader2 size={18} className="animate-spin" /> : <Mic size={18} />}
            </button>
          )}

          <div className={TEXT_GROUP}>
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKey}
            disabled={isStreaming || breakActive}
            placeholder={
              breakActive
                ? t('chat.placeholderOnBreak')
                : isListening
                ? t(isMicLive ? 'chat.placeholderHoldListening' : 'chat.micGettingReady')
                : awaitingChildTurn
                ? t('chat.placeholderYourTurn')
                : sttSupported
                ? t('chat.placeholderTypeOrMic')
                : t('chat.placeholderShareThoughts')
            }
            rows={2}
            className={`${TEXT_BOX_WIDTH} resize-none rounded-lg border border-sage-300 px-3 py-2 short:h-[2.5rem] short:py-1 short:leading-tight text-sm focus:outline-none focus:ring-2 focus:ring-sage-400 bg-white placeholder-gray-400 disabled:bg-gray-50`}
          />

          <button
            onClick={() => send()}
            disabled={isStreaming || breakActive || (!input.trim() && !pendingDrawing)}
            title={t('chat.sendMessage')}
            className={`rounded-lg ${CHAT_TARGET} bg-sage-500 text-white hover:bg-sage-600 disabled:opacity-40 disabled:cursor-not-allowed transition-all hover:scale-110 active:scale-95 disabled:hover:scale-100 flex-shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage-400 focus-visible:ring-offset-1`}
          >
            {isStreaming ? <Loader2 size={18} className="animate-spin" /> : <Send size={18} />}
          </button>
          </div>
        </div>
        <p className={`text-xs text-gray-400 mt-1.5 short:hidden ${CHAT_HINT_HIDE}`}>
          {sttSupported ? t('chat.hintHoldToTalk') : t('chat.hintEnterOnly')}
        </p>
      </div>

      {/* Map practice overlay (K-2). Nothing in it is kept after it closes. */}
      {showMapPractice && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <MapPractice
            transport={mapTransport(token, sessionConfig.student_name)}
            onClose={() => { stopSpeech(); setShowMapPractice(false) }}
            onSpeak={roundsSpeak ? speakInBedesVoice : undefined}
          />
        </Suspense>
      )}

      {/* Reasoning Practice (grades 3-12). Every question is the Logic
          catalog's own and every answer is checked by the server; only the
          round's own server-written lines are spoken, in Bede's voice. */}
      {showLogic && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <LogicPractice
            transport={logicTransport(token, sessionConfig.student_name)}
            onClose={() => { stopSpeech(); setShowLogic(false) }}
            onSpeak={roundsSpeak ? speakInBedesVoice : undefined}
          />
        </Suspense>
      )}

      {/* Music Practice (grades 3-12). Every question is built from the
          server's fixed music tables and every answer is checked by the
          server; no sound is played, and only the round's own server-written
          lines are spoken, in Bede's voice. */}
      {showMusic && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <MusicPractice
            transport={musicTransport(token, sessionConfig.student_name)}
            onClose={() => { stopSpeech(); setShowMusic(false) }}
            onSpeak={roundsSpeak ? speakInBedesVoice : undefined}
          />
        </Suspense>
      )}

      {/* Instrument Practice (kindergarten to grade 12). Every phrase is built
          and checked by the server; the keys sound tones the app makes itself,
          and only the round's own server-written lines are spoken, in Bede's voice. */}
      {showInstrument && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <InstrumentPractice
            transport={instrumentTransport(token, sessionConfig.student_name)}
            onClose={() => { stopAllTones(); stopSpeech(); setShowInstrument(false) }}
            onSpeak={roundsSpeak ? speakInBedesVoice : undefined}
            voice={toneVoice}
          />
        </Suspense>
      )}

      {/* Ear Training (grades 3-12). The tones are made by this browser from the
          child's own tap; Bede's voice goes quiet first and never overlaps them.
          Every answer is checked by the server and none is kept. */}
      {showEar && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <EarTraining
            transport={earTransport(token, sessionConfig.student_name)}
            voice={toneVoice}
            onClose={() => { stopAllTones(); stopSpeech(); setShowEar(false) }}
            onSpeak={roundsSpeak ? speakInBedesVoice : undefined}
          />
        </Suspense>
      )}

      {/* K-2 phonics practice overlay. Built and checked by the server, nothing
          kept after it closes. Spoken in Bede's own voice, like the chat. */}
      {showRecitation && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <RecitationPractice
            token={token} studentName={sessionConfig.student_name}
            onClose={() => { stopSpeech(); setShowRecitation(false) }}
            onSpeak={roundsSpeak ? speakInBedesVoice : undefined}
          />
        </Suspense>
      )}

      {showPhonics && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <K2PhonicsPractice
            transport={phonicsTransport(token, sessionConfig.student_name)}
            onClose={() => { stopSpeech(); setShowPhonics(false) }}
            onSpeak={roundsSpeak ? speakInBedesVoice : undefined}
            canSpeak={roundCanSpeak}
            onSpell={roundsSpeak ? () => { stopSpeech(); setShowPhonics(false); setShowSpelling(true) } : undefined}
          />
        </Suspense>
      )}

      {/* Sound Time's spelling step (grades 1 and 2): the child hears a word
          and taps letter tiles into order. Built and checked by the server;
          only tile positions are sent. Offered only when Bede's voice can
          speak, since every word is heard, and spoken in that voice only. */}
      {showSpelling && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <K2SpellingPractice
            transport={spellingTransport(token, sessionConfig.student_name)}
            onClose={() => { stopSpeech(); setShowSpelling(false) }}
            onSpeak={roundsSpeak ? speakInBedesVoice : undefined}
          />
        </Suspense>
      )}

      {/* K-2 practical math overlay: counters, a ten-frame, a number bond.
          Built and checked by the server. Spoken in Bede's own voice, like the
          chat: only the round's fixed, server-written lines are spoken, never
          anything the child gives (docs/K2_PRACTICE.md §7). */}
      {showMath && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <K2MathPractice
            transport={{
              load: (audio) => fetchMathLesson(token, sessionConfig.student_name, audio),
              answer: (lessonId, phase, index, choice, _submissionId) =>
                answerMathTask(token, sessionConfig.student_name, lessonId, phase, index, { choice }),
            }}
            onClose={() => { stopSpeech(); setShowMath(false) }}
            onSpeak={roundsSpeak ? speakInBedesVoice : undefined}
            canSpeak={roundCanSpeak}
          />
        </Suspense>
      )}

      {/* K-2 handwriting overlay (Letter Time): the pen shows each letter in
          the family's chosen style, the child traces and writes. Nothing the
          child writes is checked or sent; only "the round was finished" is.
          Spoken in Bede's own voice, like the chat. */}
      {showHandwriting && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <K2HandwritingPractice
            transport={handwritingTransport(token, sessionConfig.student_name)}
            onClose={() => { stopSpeech(); setShowHandwriting(false) }}
            onSpeak={roundsSpeak ? speakInBedesVoice : undefined}
            canSpeak={roundCanSpeak}
          />
        </Suspense>
      )}

      {/* Latin or Greek practice (any grade). Built and checked by the server
          from the fixed texts. Spoken in Bede's own voice, like the chat: only
          the round's fixed lines, never Greek letters and never anything the
          student taps. */}
      {classicalLanguage && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <ClassicalPractice
            language={classicalLanguage}
            transport={classicalTransport(token, sessionConfig.student_name, classicalLanguage)}
            onClose={() => { stopSpeech(); setClassicalLanguage(null) }}
            onSpeak={roundsSpeak ? speakInBedesVoice : undefined}
          />
        </Suspense>
      )}

      {/* Orator's Studio (grades 3-12). Bede reads the other parts of a scene
          in Bede's own voice, like the chat: only the passage's own lines are
          spoken, never anything the child says or types. Nothing in it is
          kept but the record that a rehearsal was finished. */}
      {oratorsStudioOpen && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <OratorsStudio
            token={token} transport={householdOratorTransport(token, sessionConfig.student_name)}
            onClose={() => { stopSpeech(); setOratorsStudioOpen(false) }}
            onSpeak={roundsSpeak ? speakInBedesVoice : undefined}
          />
        </Suspense>
      )}

      {/* Essay Studio (grades 6-12). The draft saves itself; closing (or a
          break starting) saves whatever is left before the sheet goes. */}
      {essayDraftId && token && sessionConfig?.student_name && (
        <Suspense fallback={<StudioLoading />}>
          <EssayStudio
            token={token}
            studentName={sessionConfig.student_name}
            draftId={essayDraftId}
            onClose={closeEssay}
          />
        </Suspense>
      )}

      {/* Handwriting overlay */}
      {showCanvas && (
        <Suspense fallback={<StudioLoading />}>
          <HandwritingCanvas
            onSubmit={handleDrawingSubmit}
            onCancel={handleDrawingCancel}
            subject={currentSubject}
            gradeStage={gradeStage}
            // Whose page this is, for as long as this session lasts. The
            // canvas unmounts every time the child goes back to the chat, so
            // without this the work would go with it (see
            // utils/canvasPersistence.ts). Student name where there is one,
            // role otherwise: both are stable for the session, and neither
            // reaches the server.
            persistKey={sessionConfig?.student_name || role || 'session'}
          />
        </Suspense>
      )}
    </div>
  )
}

interface MsgProps {
  msg: {
    id: string
    role: 'user' | 'assistant' | 'system'
    content: string
    tool?: string
    visualAid?: import('../types').VisualAidData
    essay?: import('../store/sessionStore').EssayInvitation
    timestamp: Date
  }
  studentName: string
  // The reader's chosen bubble color (useChatTheme) — passed down from the
  // one hook instance at the top of SocraticChat rather than re-subscribing
  // in every bubble.
  bubbleClass: string
  /** Reopens map practice from its card. */
  onOpenMap?: () => void
  /** Reopens phonics practice from its card. */
  onOpenPhonics?: () => void
  /** Reopens math practice from its card. */
  onOpenMath?: () => void
  /** Reopens handwriting practice (Letter Time) from its card. */
  onOpenHandwriting?: () => void
  /** Reopens a Latin or Greek practice round from its card. */
  onOpenClassical?: (language: ClassicalLanguage) => void
  /** Opens Orator's Studio from Bede's card. */
  onOpenOrator?: () => void
  /** Reopens Reasoning Practice from its card. */
  onOpenLogic?: () => void
  /** Reopens Music Practice from its card. */
  onOpenMusic?: () => void
  /** Reopens Instrument Practice from its card. */
  onOpenInstrument?: () => void
  /** Reopens Ear Training from its card. */
  onOpenEar?: () => void
  /** What the Essay Studio card's buttons need. */
  essayCard?: {
    token: string
    studentName: string
    subject: import('../types').Subject
    timeRemainingSeconds: number | null
    disabled: boolean
    refreshKey: number
    onOpen: (draftId: string) => void
  }
}

/** The math card's prefix (services/k2_practice's CARD_PREFIX["math"]), the
 * same in every locale, so a stored card reopens the right round. */
const MATH_CARD_PREFIX = '\u{1F522} '
/** Letter Time's card prefix (CARD_PREFIX["handwriting"], a pencil), likewise. */
const HANDWRITING_CARD_PREFIX = '\u270F\uFE0F '
/** The Greek round's card prefix (ai_service's
 * CLASSICAL_PRACTICE_CARD_PREFIX["greek"], an amphora); the Latin card's is a
 * classical building. Same in every locale, so a stored card reopens the
 * right language. */
export const GREEK_PRACTICE_CARD_PREFIX = '\u{1F3FA} '

// Memoized: while Bede streams, only the placeholder message object changes
// (sessionStore.appendAssistantChunk keeps every other message identical),
// so every other bubble can skip its render.
const MessageBubble = memo(function MessageBubble({ msg, studentName, bubbleClass, onOpenMap, onOpenPhonics, onOpenMath, onOpenHandwriting, onOpenOrator, onOpenLogic, onOpenMusic, onOpenInstrument, onOpenEar, onOpenClassical, essayCard }: MsgProps) {
  const { t } = useTranslation()
  if (msg.role === 'system') {
    return (
      <div className="flex justify-center">
        <div className="text-xs text-gray-400 bg-white border border-gray-100 rounded-full px-3 py-1 italic">
          {msg.content}
        </div>
      </div>
    )
  }

  if (msg.visualAid) {
    return <VisualAidCard aid={msg.visualAid} />
  }

  if (msg.tool) {
    const isCelebration = msg.tool === 'celebrate_discovery'
    const toolAccent: Record<string, string> = {
      request_narration:   'border-l-[3px] border-amber-400 bg-amber-50/70',
      invite_handwriting:  'border-l-[3px] border-purple-400 bg-purple-50/70',
      invite_map_practice: 'border-l-[3px] border-sage-400 bg-sage-50/70',
      invite_practice:     'border-l-[3px] border-sage-400 bg-sage-50/70',
      invite_logic_practice: 'border-l-[3px] border-sage-400 bg-sage-50/70',
      invite_music_practice: 'border-l-[3px] border-sage-400 bg-sage-50/70',
      invite_instrument_practice: 'border-l-[3px] border-sage-400 bg-sage-50/70',
      invite_ear_training: 'border-l-[3px] border-sage-400 bg-sage-50/70',
      invite_essay_studio: 'border-l-[3px] border-navy-400 bg-parchment-100/80',
      invite_orators_studio: 'border-l-[3px] border-navy-400 bg-parchment-100/80',
      invite_classical_practice: 'border-l-[3px] border-sage-400 bg-sage-50/70',
      offer_socratic_hint: 'border-l-[3px] border-navy-300 bg-navy-50/70',
      celebrate_discovery: 'border-l-[3px] border-emerald-400 bg-gradient-to-r from-emerald-50 to-emerald-50/40 shadow-sm shadow-emerald-100',
      connect_to_faith:    'border-l-[3px] border-gold-400 bg-gold-50/70',
      subject_complete:    'border-l-[3px] border-navy-400 bg-navy-50/70 font-medium',
    }
    const cls = toolAccent[msg.tool] ?? 'border-l-[3px] border-gray-300 bg-gray-50/70'
    return (
      <div className={`pl-3 pr-4 py-2.5 rounded-r-xl text-sm leading-[var(--bede-line-height,1.625)] text-gray-700 ${isCelebration ? 'animate-celebrate' : 'animate-slide-up'} ${cls}`}>
        {isCelebration && <Sparkles size={14} className="inline-block mr-1.5 mb-0.5 text-emerald-500" />}
        {renderEmphasis(msg.content)}
        {msg.tool === 'invite_practice' && msg.content.startsWith(MATH_CARD_PREFIX) && onOpenMath && (
          <button
            type="button" onClick={onOpenMath}
            className="mt-2 block min-h-14 rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('k2Math.open')}
          </button>
        )}
        {msg.tool === 'invite_practice' && msg.content.startsWith(HANDWRITING_CARD_PREFIX) && onOpenHandwriting && (
          <button
            type="button" onClick={onOpenHandwriting}
            className="mt-2 block min-h-14 rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('k2Handwriting.open')}
          </button>
        )}
        {msg.tool === 'invite_practice' && !msg.content.startsWith(MATH_CARD_PREFIX)
          && !msg.content.startsWith(HANDWRITING_CARD_PREFIX) && onOpenPhonics && (
          <button
            type="button" onClick={onOpenPhonics}
            className="mt-2 block min-h-14 rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('k2Phonics.open')}
          </button>
        )}
        {msg.tool === 'invite_essay_studio' && essayCard && (
          <EssayStudioCardActions
            {...essayCard}
            prompt={msg.essay?.prompt ?? ''}
            suggestedExercise={msg.essay?.exercise ?? null}
          />
        )}
        {msg.tool === 'invite_classical_practice' && onOpenClassical && (
          <button
            type="button"
            onClick={() => onOpenClassical(msg.content.startsWith(GREEK_PRACTICE_CARD_PREFIX) ? 'greek' : 'latin')}
            className="mt-2 block min-h-14 rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('classicalPractice.open')}
          </button>
        )}
        {msg.tool === 'invite_orators_studio' && onOpenOrator && (
          <button
            type="button" onClick={onOpenOrator}
            className="mt-2 block min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('oratorsStudio.open')}
          </button>
        )}
        {msg.tool === 'invite_logic_practice' && onOpenLogic && (
          <button
            type="button" onClick={onOpenLogic}
            className="mt-2 block min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('logicPractice.open')}
          </button>
        )}
        {msg.tool === 'invite_music_practice' && onOpenMusic && (
          <button
            type="button" onClick={onOpenMusic}
            className="mt-2 block min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('musicPractice.open')}
          </button>
        )}
        {msg.tool === 'invite_instrument_practice' && onOpenInstrument && (
          <button
            type="button" onClick={onOpenInstrument}
            className="mt-2 block min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('instrumentPractice.open')}
          </button>
        )}
        {msg.tool === 'invite_ear_training' && onOpenEar && (
          <button
            type="button" onClick={onOpenEar}
            className="mt-2 block min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('earTraining.open')}
          </button>
        )}
        {msg.tool === 'invite_map_practice' && onOpenMap && (
          <button
            type="button" onClick={onOpenMap}
            className="mt-2 block min-h-[44px] rounded-lg bg-navy-700 px-4 py-2 text-sm font-medium text-white hover:bg-navy-600"
          >
            {t('mapPractice.open')}
          </button>
        )}
      </div>
    )
  }

  // The lesson text reads its LINE HEIGHT from a custom property rather than
  // taking `leading-relaxed` directly. A plain `leading-*` here SHADOWS the
  // parent's line-spacing setting: a property set on an element always beats
  // one inherited from an ancestor, so the setting reached the surrounding
  // chrome and never a word the child reads. The fallback is exactly what
  // `leading-relaxed` compiles to, so a family with no setting gets
  // byte-identical rendering. Verified in real Chromium; jsdom evaluates no
  // cascade and cannot see it.
  //
  // `text-sm` stays a plain class deliberately: text SIZE is `useTextScale`'s
  // job (a floating control on every screen, scaling the root font size), and
  // `text-sm` is in rem so it scales with it. Making font-size a second
  // per-student setting here is what decision register entry 24 removed.
  const isUser = msg.role === 'user'
  return (
    <div className={`flex ${isUser ? 'justify-end' : 'justify-start'} animate-fade-in`}>
      <div
        className={`max-w-[80%] rounded-2xl px-4 py-3 text-sm leading-[var(--bede-line-height,1.625)] ${
          isUser
            ? `${bubbleClass} text-white rounded-br-sm`
            : 'bg-parchment-50 border border-sage-200 text-gray-800 rounded-bl-sm shadow-sm'
        }`}
      >
        {!isUser && <div className="text-xs font-semibold text-sage-700 mb-1">Bede</div>}
        {/* white/85 (not a sage tint) so the name stays legible on every
            bubble color, not only the green default */}
        {isUser && <div className="text-xs font-semibold text-white/85 mb-1">{studentName}</div>}
        <div className="whitespace-pre-wrap">{renderEmphasis(msg.content)}</div>
      </div>
    </div>
  )
})
