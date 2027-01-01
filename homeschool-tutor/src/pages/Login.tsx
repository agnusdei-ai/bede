import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { useTranslation, Trans } from 'react-i18next'
import { Globe, Lock, User, Star, Mic } from 'lucide-react'
import { login, educatorPasskeyLogin, fetchEducatorPilotMode, fetchAvailableLocales, fetchStudentConfig, type AvailableLocale, type LoginResult, type MfaMethod } from '../services/api'
import { unlockSpeechForSession } from '../hooks/useTextToSpeech'
// The shared instance, not useTranslation()'s: the hook hands out a copy whose
// language is fixed at that render.
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import { fetchSignInPaused, signOutOnServer } from '../services/openSessions'
import VoiceVerification from '../components/VoiceVerification'
import ParentMfaVerification from '../components/ParentMfaVerification'
import AccountRecovery from '../components/AccountRecovery'
import AdultSignIn from '../components/AdultSignIn'
import { fetchAdultStatus, type AdultStatus } from '../services/adultAuth'
import { AgnusDeiLogo, AgnusDeiMark, TrademarkNotice, TrademarkSup } from '../components/BedeMark'
import { Fleuron, IlluminatedInitial, IlluminatedPage } from '../components/IlluminatedPage'
import type { VerifyResult } from '../services/voiceApi'
import { ApiRequestError } from '../utils/requestFailure'
import { safeReturnTo } from '../utils/safeRedirect'
import { detectPasskeyReadiness, passkeyGuidance, type PasskeyReadiness } from '../services/webauthn'
import { LOGOUT_NOTICE_KEYS, takeLogoutNotice, type LogoutReason } from '../utils/logoutNotice'

type Phase = 'login' | 'voice-verify' | 'parent-mfa' | 'account-recovery'

export default function Login() {
  const { t } = useTranslation()
  const [role, setRole] = useState<'parent' | 'child' | 'educator'>('parent')
  const [educatorUsername, setEducatorUsername] = useState('')
  const [educatorMode, setEducatorMode] = useState(false)
  const [modeCheck, setModeCheck] = useState<'checking' | 'ready' | 'unavailable'>('checking')
  const [educatorPasskeyReadiness, setEducatorPasskeyReadiness] = useState<PasskeyReadiness | null>(null)
  const [credential, setCredential] = useState('')
  useEffect(() => {
    if (role !== 'educator') return
    let active = true
    void detectPasskeyReadiness().then(value => { if (active) setEducatorPasskeyReadiness(value) })
    return () => { active = false }
  }, [role])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [phase, setPhase] = useState<Phase>('login')
  const [pendingToken, setPendingToken] = useState('')
  const [pendingMfaMethods, setPendingMfaMethods] = useState<MfaMethod[]>([])
  const [studentName, setStudentName] = useState('')

  // Bede is being updated: asked on arrival and after any refused sign-in, so
  // every way of signing in says the same plain words.
  const [paused, setPaused] = useState(false)
  const checkPaused = async () => {
    const now = await fetchSignInPaused()
    setPaused(now)
    return now
  }
  useEffect(() => { void checkPaused() }, [])

  // Locale toggle — only rendered when this deployment has actually opted
  // into offering a non-English login choice (GET /auth/locales). Chosen
  // fresh at every login, tied to this login rather than to a student's own
  // identity — a bilingual household can pick differently each time. The
  // login screen itself switches language live the moment it's tapped, for
  // an immersive experience from the very first screen, not just once
  // inside the tutoring session.
  const [availableLocales, setAvailableLocales] = useState<AvailableLocale[]>([])
  // Read from i18n, never kept beside it: the language the page is showing is
  // the language that gets sent, on first load, after a sign-out, and after
  // the toggle.
  const selectedLocale = i18n.resolvedLanguage ?? 'en'

  const checkAccessMode = () => {
    setModeCheck('checking')
    fetchEducatorPilotMode()
      .then(value => {
        setEducatorMode(value.enabled)
        setModeCheck('ready')
      })
      .catch(() => setModeCheck('unavailable'))
  }
  useEffect(() => {
    fetchAvailableLocales()
      .then((locales) => {
        setAvailableLocales(locales)
        // The server signs in anything it does not offer as English, so the
        // page must not stay in a language the lesson will not be in.
        const shown = i18n.resolvedLanguage
        if (shown !== 'en' && !locales.some((l) => l.code === shown)) void i18n.changeLanguage('en')
      })
      .catch(() => setAvailableLocales([]))
    checkAccessMode()
  }, [])

  // Consumed in an effect rather than a useState initializer on purpose:
  // StrictMode double-invokes render (and therefore lazy initializers) in
  // development, which would take the notice on the first pass and get null
  // on the second — the message would vanish in dev and work in production,
  // the worst way for this to be wrong. An effect double-runs too, but the
  // `if (reason)` guard makes the second run a no-op instead of a clear.
  const [logoutNotice, setLogoutNotice] = useState<LogoutReason | null>(null)
  useEffect(() => {
    const reason = takeLogoutNotice()
    if (reason) setLogoutNotice(reason)
  }, [])

  // A parent or administrator who set up sign-in without a password gets no
  // password field (components/AdultSignIn.tsx).
  const [adult, setAdult] = useState<AdultStatus | null>(null)
  useEffect(() => {
    let active = true
    void fetchAdultStatus().then(value => { if (active) setAdult(value) })
    return () => { active = false }
  }, [])
  const passwordless = role === 'parent' && !!adult?.enrolled
  // Setup gave nobody a password, and nobody has set up sign-in yet.
  const setUpFirst = role === 'parent' && !adult?.enrolled && adult?.password === false

  const chooseLocale = (code: string) => {
    void i18n.changeLanguage(code)
  }

  const navigate = useNavigate()
  const [searchParams] = useSearchParams()

  // ?returnTo=/session?student=emma — preserved through the auth redirect.
  //
  // NEVER navigate to this raw. It is an attacker-controllable query
  // parameter on the public login URL, and every navigate() below fires
  // AFTER setAuth() — an unvalidated value hands a just-authenticated
  // parent or child to an off-site page at the moment they are most
  // primed to trust it. safeReturnTo() enforces "single in-app absolute
  // path or use the fallback"; see utils/safeRedirect.ts for the full
  // reasoning and the react-router advisory class it does not rely on the
  // router to have fixed.
  const returnTo = searchParams.get('returnTo') ?? ''

  // Resolved once, here, so no call site can accidentally reintroduce a
  // raw decodeURIComponent(returnTo). Both roles' fallbacks are applied
  // at the call sites below, which know which one they want.
  // Once this page has told a parent to finish something in Setup, a parent
  // sign-in goes there, even on a tablet link that points at a lesson.
  const [parentNeedsSetup, setParentNeedsSetup] = useState(false)
  const parentTarget = parentNeedsSetup ? '/setup' : safeReturnTo(returnTo, '/setup')
  const childTarget = safeReturnTo(returnTo, '/session')

  // Extract student name from the returnTo URL if present. Read off the
  // VALIDATED path rather than the raw parameter — a value we refused to
  // navigate to has no business seeding a student lookup either.
  const studentFromUrl = (() => {
    try {
      const inner = new URLSearchParams(childTarget.split('?')[1] ?? '')
      return inner.get('student') ?? ''
    } catch {
      return ''
    }
  })()

  const { setAuth } = useSessionStore()

  // The learner a child is signing in as: the tablet link's ?student= when
  // there is one, otherwise the name typed on the child tab. Sent with the
  // PIN so a child with their own PIN (core/child_pin.py) signs in as
  // themselves; blank keeps the shared family PIN working as before.
  const signInName = studentFromUrl || studentName.trim()
  const childDestination = studentFromUrl || !signInName
    ? childTarget
    : `/session?student=${encodeURIComponent(signInName)}`

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    // Must happen synchronously in this gesture, before any await — see
    // hooks/useTextToSpeech.ts. This is a single-page app, so unlocking here
    // (the first real user interaction) covers the session view too, even
    // though the actual auto-spoken opener fires much later via an
    // unrelated async effect with no gesture of its own.
    unlockSpeechForSession()
    setError('')
    setLoading(true)
    // A child's sign-in that never reaches the lesson is ended below, so it
    // does not count as somebody still using Bede.
    let unused: string | null = null
    try {
      const result = role === 'educator'
        ? await educatorPasskeyLogin(educatorUsername)
        : role === 'child' && signInName
          ? await login(role, credential, selectedLocale, signInName)
          : await login(role, credential, selectedLocale)

      if (role === 'parent') {
        if (result.mfaRequired) {
          setPendingToken(result.accessToken)
          setPendingMfaMethods(result.mfaMethods)
          setPhase('parent-mfa')
          return
        }
        setAuth(result.accessToken, 'parent', selectedLocale)
        navigate(parentTarget)
        return
      }

      if (role === 'educator') {
        setAuth(result.accessToken, 'educator', selectedLocale)
        setCredential('')
        navigate('/classroom')
        return
      }

      const token = result.accessToken
      unused = token

      // The PIN was right, but the voice check and the lesson both need to
      // know which child this is.
      if (!signInName) {
        setError(t('login.nameNeeded'))
        return
      }

      // Child: check if voice verification is required for this student
      try {
        const config = await fetchStudentConfig(token, signInName)
        if (config.voice_required === false) {
          // Mute student or accessibility mode — skip voice check entirely
          unused = null
          setAuth(token, 'child', selectedLocale)
          navigate(childDestination)
          return
        }
      } catch (err) {
        if (err instanceof ApiRequestError && err.status === 403) {
          // No parent has assigned this device to a learner. The voice check
          // would be refused for the same reason, so stop here and say so.
          setParentNeedsSetup(true)
          setError(t('voiceCheck.deviceNotSetUp'))
          return
        }
        if (err instanceof ApiRequestError && err.status === 401) {
          // The sign-in ran out, so the voice check would be refused too.
          setCredential('')
          setError(t('login.signInAgain'))
          return
        }
        // Anything else: the voice check is the default, and it explains and
        // offers a way out of its own failures.
      }

      unused = null
      setPendingToken(token)
      setPhase('voice-verify')
    } catch (err: unknown) {
      if (await checkPaused()) return
      setError(err instanceof DOMException && err.name === 'NotAllowedError'
        ? 'Passkey prompt was canceled. You can try again without an account lockout.'
        : role === 'child' && err instanceof Error && err.message === 'Invalid credentials'
          ? t('login.childPinError')
          : err instanceof Error ? err.message : 'Login failed')
    } finally {
      if (unused) void signOutOnServer(unused)
      setLoading(false)
    }
  }

  const handleVoiceVerified = (_result: VerifyResult) => {
    setAuth(pendingToken, 'child', selectedLocale)
    navigate(childDestination)
  }

  // Back to the sign-in form. The PIN has to be typed again.
  const leaveVoiceCheck = (nextRole: 'parent' | 'child') => {
    void signOutOnServer(pendingToken)
    setPendingToken('')
    setCredential('')
    setRole(nextRole)
    if (nextRole === 'parent') setParentNeedsSetup(true)
    setPhase('login')
  }

  const handleMfaVerified = (result: LoginResult) => {
    setAuth(result.accessToken, 'parent', selectedLocale)
    navigate(parentTarget)
  }

  if (phase === 'parent-mfa') {
    return (
      <ParentMfaVerification
        pendingToken={pendingToken}
        methods={pendingMfaMethods}
        onVerified={handleMfaVerified}
      />
    )
  }

  if (phase === 'account-recovery') {
    return <AccountRecovery onDone={() => setPhase('login')} />
  }

  if (phase === 'voice-verify') {
    return (
      <div className="min-h-screen bg-gradient-to-br from-parchment-100 via-parchment-50 to-gold-100">
        <VoiceVerification
          studentName={signInName}
          token={pendingToken}
          passwordClosed={adult?.password === false}
          onVerified={handleVoiceVerified}
          onBack={() => leaveVoiceCheck('child')}
          onParentSignIn={() => leaveVoiceCheck('parent')}
        />
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-gradient-to-br from-parchment-100 via-parchment-50 to-sage-100 flex items-center justify-center px-4 pb-4 pt-16 sm:p-4">
      <IlluminatedPage>
        {/* Header: Bede's portrait in an oval frame, the illuminated title,
            one line, then a fleuron (owner choice 2026-11-29). */}
        <div className="text-center">
          <div className="relative mx-auto mb-5 w-[128px]">
            <img
              src="/bede-portrait.webp"
              alt="Bede"
              className="h-[160px] w-[128px] rounded-[50%] border-2 border-sage-400 object-cover object-top shadow-md ring-2 ring-gold-300 ring-offset-4 ring-offset-parchment-50"
            />
            <AgnusDeiMark className="absolute -bottom-1 -right-4 h-[48px] w-[48px] drop-shadow-md" />
          </div>
          <h1 className="font-display text-4xl font-bold tracking-wide text-sage-800">
            <IlluminatedInitial word="Bede" /><TrademarkSup />
          </h1>
          <p className="mt-2 font-display text-base italic text-sage-700">{t('login.tagline')}</p>
          {studentFromUrl && (
            <p className="text-sm font-medium text-navy-700 mt-2">
              {t('login.welcome', { name: studentFromUrl })}
            </p>
          )}
        </div>

        <Fleuron />

        {/* Language toggle — only rendered when this deployment offers one */}
        {availableLocales.length > 0 && (
          <div className="flex items-center justify-center gap-2 mb-6">
            <Globe size={14} className="text-gray-400" />
            <div className="flex rounded-lg border border-navy-200 overflow-hidden">
              <button
                type="button"
                onClick={() => chooseLocale('en')}
                className={`px-3 py-1 text-xs font-medium transition-colors ${
                  selectedLocale === 'en' ? 'bg-navy-500 text-white' : 'bg-white text-gray-600 hover:bg-navy-50'
                }`}
              >
                English
              </button>
              {availableLocales.map((l) => (
                <button
                  key={l.code}
                  type="button"
                  onClick={() => chooseLocale(l.code)}
                  className={`px-3 py-1 text-xs font-medium transition-colors border-l border-navy-200 ${
                    selectedLocale === l.code ? 'bg-navy-500 text-white' : 'bg-white text-gray-600 hover:bg-navy-50'
                  }`}
                >
                  {/* The backend's display name is "Spanish (Español)" — an
                      English gloss for admin/log contexts. The toggle itself
                      should read as a native speaker's own language name
                      (an endonym), same as "English" on the other button, so
                      show just the parenthetical when present. */}
                  {l.name.match(/\(([^)]+)\)/)?.[1] ?? l.name}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Why you're looking at this screen, when nobody asked to be.
            Placed ABOVE the form and styled amber rather than red: it's an
            explanation of something already finished, not a complaint about
            the credential they haven't typed yet. The red box further down
            is for that, and the two must never be mistaken for each other. */}
        {logoutNotice && (
          <div
            role="status"
            className="mb-6 text-sm text-amber-900 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2.5"
          >
            {t(LOGOUT_NOTICE_KEYS[logoutNotice])}
          </div>
        )}

        {modeCheck !== 'ready' && (
          <div role={modeCheck === 'unavailable' ? 'alert' : 'status'}
            className="mb-6 rounded-lg border border-amber-200 bg-amber-50 text-amber-900 px-4 py-3 text-sm">
            {modeCheck === 'checking'
              ? 'Checking whether this is a school or homeschool installation…'
              : 'Bede cannot verify this installation’s access mode. Check the local Bede service before signing in.'}
            {modeCheck === 'unavailable' && (
              <button type="button" className="ml-3 underline font-semibold"
                onClick={checkAccessMode}>Retry connection</button>
            )}
          </div>
        )}

        {paused && (
          <div role="status" className="mb-6 space-y-3 rounded-lg border border-amber-200 bg-amber-50 text-amber-900 px-4 py-3 text-sm">
            <p>{t(role === 'child' || studentFromUrl ? 'login.pausedChild' : 'login.pausedAdult')}</p>
            <button type="button" className="underline font-semibold" onClick={() => void checkPaused()}>{t('login.pausedRetry')}</button>
          </div>
        )}

        {/* Role toggle */}
        {!paused && modeCheck === 'ready' && <div className="flex flex-wrap rounded-lg border border-sage-300 overflow-hidden mb-6">
          {(educatorMode ? ['parent', 'educator'] as const : ['parent', 'child'] as const).map((r) => (
            <button
              key={r}
              onClick={() => { setRole(r); setCredential('') }}
              className={`min-w-[8rem] flex-1 py-2.5 text-sm font-medium transition-colors capitalize ${
                role === r ? 'bg-sage-600 text-white' : 'bg-white text-sage-800 hover:bg-sage-50'
              }`}
            >
              {r === 'parent'
                ? <span className="flex items-center justify-center gap-1.5"><User size={13} /> {t('login.roleParent')}</span>
                : r === 'child'
                  ? <span className="flex items-center justify-center gap-1.5"><Star size={13} /> {t('login.roleChild')}</span>
                  : <span className="flex items-center justify-center gap-1.5"><User size={13} /> Classical Educator</span>
              }
            </button>
          ))}
        </div>}

        {!paused && modeCheck === 'ready' && passwordless && adult && (
          <AdultSignIn status={adult} locale={selectedLocale}
            onSignedIn={(token) => { setAuth(token, 'parent', selectedLocale); navigate(parentTarget) }} />
        )}

        {!paused && modeCheck === 'ready' && setUpFirst && (
          <div className="space-y-3 text-center">
            <p className="text-sm font-semibold text-navy-800">{t('adult.finishTitle')}</p>
            <p className="text-sm text-gray-700">{t('adult.finishHelp')}</p>
            <Link to="/adult-recover" className="block w-full py-3 bg-sage-600 text-white rounded-lg font-medium hover:bg-sage-700">
              {t('adult.finishButton')}
            </Link>
          </div>
        )}

        {!paused && modeCheck === 'ready' && !passwordless && !setUpFirst && <form onSubmit={handleSubmit} className="space-y-4">
          {role === 'educator' && (
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1.5" htmlFor="educator-username">Instructor username</label>
              <input id="educator-username" className="w-full border rounded-lg px-3 py-2.5 text-sm"
                autoComplete="username" required value={educatorUsername}
                onChange={(e) => setEducatorUsername(e.target.value)} />
            </div>
          )}
          {role === 'child' && !studentFromUrl && (
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1.5" htmlFor="child-name">
                {t('login.labelChildName')}
              </label>
              <input
                id="child-name"
                value={studentName}
                onChange={(e) => setStudentName(e.target.value)}
                placeholder={t('login.placeholderChildName')}
                autoComplete="off"
                maxLength={100}
                className="w-full px-3 py-2.5 border border-navy-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-navy-400"
              />
              <p className="text-xs text-gray-500 mt-1">{t('login.childNameHint')}</p>
            </div>
          )}
          {role !== 'educator' && <div>
            <label className="block text-sm font-medium text-gray-700 mb-1.5" htmlFor="login-credential">
              {role === 'child' ? t('login.labelStudentPin') : t('login.labelParentPassword')}
            </label>
            <div className="relative">
              <Lock size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
              <input
                id="login-credential"
                type="password"
                value={credential}
                onChange={(e) => setCredential(e.target.value)}
                placeholder={role === 'child' ? t('login.placeholderPin') : t('login.placeholderPassword')}
                inputMode={role === 'child' ? 'numeric' : 'text'}
                className="w-full pl-9 pr-4 py-2.5 border border-navy-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-navy-400"
                required
              />
            </div>
          </div>}

          {role === 'educator' && (
            <p className="text-sm text-sage-700" role="note">
              Use the passkey enrolled through your school invitation.
              {educatorPasskeyReadiness && <> {passkeyGuidance(educatorPasskeyReadiness)}</>}
              Bede never receives your biometric or device PIN. If your key
              is lost, ask your authorized school administrator for recovery.
            </p>
          )}

          {role === 'parent' && (
            <button
              type="button"
              onClick={() => setPhase('account-recovery')}
              className="text-xs text-navy-500 hover:text-navy-700 hover:underline -mt-2"
            >
              Forgot password?
            </button>
          )}

          {role === 'parent' && adult && (
            <Link to="/adult-recover" className="block text-xs text-navy-500 hover:text-navy-700 hover:underline">
              {t('adult.setUpLink')}
            </Link>
          )}

          {role === 'child' && !studentFromUrl && (
            <div className="flex items-start gap-2.5 bg-navy-50 border border-navy-200 rounded-lg px-3 py-2.5">
              <Mic size={16} className="text-navy-500 flex-shrink-0 mt-0.5" />
              <div className="text-xs text-navy-700">
                <p className="font-semibold">{t('login.voiceCheckTitle')}</p>
                <p className="text-navy-600 mt-0.5">{t('login.voiceCheckBody')}</p>
              </div>
            </div>
          )}

          {error && (
            <div className="text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading || (role === 'educator' ? !educatorUsername.trim() : !credential)}
            className="w-full py-3 bg-sage-600 text-white rounded-lg font-medium hover:bg-sage-700 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          >
            {loading ? t('login.checking') : role === 'parent' ? t('login.submitParent') : role === 'educator' ? 'Continue with passkey' : t('login.submitChild')}
          </button>
        </form>}

        <p className="text-center text-xs text-gray-400 mt-6 leading-relaxed">
          <Trans i18nKey="login.quote" components={{ italic: <em /> }} />
        </p>
        <div className="flex flex-col items-center gap-1.5 mt-4">
          <AgnusDeiLogo className="h-10 opacity-80" />
          <TrademarkNotice className="text-center" />
        </div>
      </IlluminatedPage>
    </div>
  )
}
