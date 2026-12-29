import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { useTranslation } from 'react-i18next'
import AdultFrame, { Field, adultErrorKey, buttonClass, plainButtonClass } from '../components/AdultFrame'
import { type IssuedKit, enrolPasskey, fetchAdultStatus, finishAuthenticator, startAuthenticator } from '../services/adultAuth'
import { webauthnSupported } from '../services/webauthn'

const PIN_SHAPE = /^\d{6,12}$/

function readLink() {
  const parts = new URLSearchParams(window.location.hash.slice(1))
  return { ticket: parts.get('ticket') ?? '', needsPin: parts.get('pin') === 'current' }
}

/** One-time setup: a PIN, then a passkey or authenticator app, then the
 *  Recovery Kit, shown once. The link stays in memory only. */
export default function AdultEnroll() {
  const { t } = useTranslation()
  const [{ ticket, needsPin }] = useState(readLink)
  const [pin, setPin] = useState('')
  const [again, setAgain] = useState('')
  const [passkeys, setPasskeys] = useState<boolean | null>(null)
  // What a new PIN or authenticator app would replace for every adult.
  const [inUse, setInUse] = useState({ pin: false, app: false })
  const [app, setApp] = useState<{ secret: string; otpauth_uri: string } | null>(null)
  const [code, setCode] = useState('')
  const [kit, setKit] = useState('')
  const [kitId, setKitId] = useState('')
  const [step, setStep] = useState<'why' | 'keep' | 'check'>('why')
  const [proof, setProof] = useState('')
  const [replaced, setReplaced] = useState(false)
  const [done, setDone] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    // Take the one-time link out of the address bar and history.
    window.history.replaceState(window.history.state, '', window.location.pathname)
    void fetchAdultStatus().then(s => {
      setInUse({ pin: !!s?.enrolled, app: !!s?.methods.includes('authenticator_and_pin') })
      setPasskeys(!!s?.passkeys_available && webauthnSupported())
    })
  }, [])

  const pinReady = PIN_SHAPE.test(pin) && (needsPin || pin === again)

  const run = async (work: () => Promise<void>) => {
    setError('')
    setBusy(true)
    try {
      await work()
    } catch (err) {
      setError(t(adultErrorKey(err, needsPin ? 'adult.refused' : 'adult.linkBad')))
    } finally {
      setBusy(false)
    }
  }

  // No new Kit means the family keeps the one they already have.
  const finished = (issued: IssuedKit) => {
    if (!issued.kit) return setDone(true)
    setReplaced(issued.replaced)
    setKitId(issued.id)
    setKit(issued.kit)
  }

  // Offered as a choice, never done for them.
  const saveCopy = () => {
    const file = new Blob([`${t('adult.kitTitle')}\n${t('adult.kitId')} ${kitId}\n\n${kit}\n`], { type: 'text/plain' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(file)
    link.download = `bede-recovery-kit-${kitId}.txt`
    link.click()
    URL.revokeObjectURL(link.href)
  }
  const bare = (s: string) => s.replace(/[\s-]/g, '').toUpperCase()

  const alert = error && <p role="alert" className="text-sm text-red-700">{error}</p>

  if (!ticket) {
    return (
      <AdultFrame title={t('adult.title')}>
        <p role="alert" className="text-sm text-red-700">{t('adult.linkMissing')}</p>
        <Link to="/adult-recover" className={`${buttonClass} block text-center`}>{t('adult.newLink')}</Link>
      </AdultFrame>
    )
  }

  if (done) {
    return (
      <AdultFrame title={t('adult.done')}>
        <p className="text-sm text-gray-700">{t('adult.doneNext')}</p>
        <Link to="/" className={`${buttonClass} block text-center`}>{t('adult.toSignIn')}</Link>
      </AdultFrame>
    )
  }

  if (kit) {
    return (
      <AdultFrame title={t('adult.kitTitle')}>
        {step === 'why' && (
          <>
            <p className="text-sm text-gray-700">{t('adult.kitHelp')}</p>
            {replaced && <p className="text-sm font-semibold text-navy-800">{t('adult.kitKeepOld')}</p>}
            <p className="text-sm text-gray-700">{t('adult.kitSkipCost')}</p>
            <button type="button" className={buttonClass} onClick={() => setStep('keep')}>{t('adult.continue')}</button>
          </>
        )}
        {step === 'keep' && (
          <>
            <p className="text-sm text-gray-700">{t('adult.kitKeep')}</p>
            <code data-testid="recovery-kit" className="block text-center text-sm bg-navy-50 rounded-lg px-3 py-3 break-all select-all">{kit}</code>
            <p className="text-center text-xs text-gray-600">{t('adult.kitId')} {kitId}</p>
            <button type="button" className={plainButtonClass} onClick={() => window.print()}>{t('adult.print')}</button>
            <button type="button" className={plainButtonClass} onClick={saveCopy}>{t('adult.kitSave')}</button>
            <button type="button" className={buttonClass} onClick={() => setStep('check')}>{t('adult.continue')}</button>
          </>
        )}
        {step === 'check' && (
          <>
            <Field id="kit-proof" label={t('adult.kitProve')} value={proof} autoComplete="off"
              onChange={e => setProof(e.target.value)} />
            <button type="button" className={buttonClass} onClick={() => setDone(true)}
              disabled={bare(proof) !== bare(kit).slice(-8)}>{t('adult.kitSaved')}</button>
            <button type="button" className={plainButtonClass} onClick={() => setStep('keep')}>{t('adult.goBack')}</button>
            <button type="button" className={plainButtonClass} onClick={() => setDone(true)}>{t('adult.kitSkip')}</button>
            <p className="text-xs text-gray-600">{t('adult.kitSkipCost')}</p>
          </>
        )}
      </AdultFrame>
    )
  }

  return (
    <AdultFrame title={t('adult.title')}>
      {needsPin ? (
        <Field id="adult-pin" secret label={t('adult.currentPin')} inputMode="numeric" autoComplete="off"
          value={pin} onChange={e => setPin(e.target.value)} />
      ) : (
        <fieldset className="space-y-3">
          <legend className="text-sm font-semibold text-navy-800 mb-1">{t('adult.pinTitle')}</legend>
          <p className="text-xs text-gray-600">{t('adult.pinHelp')}</p>
          {inUse.pin && <p className="text-sm font-semibold text-navy-800">{t('adult.pinReplaces')}</p>}
          <Field id="adult-pin" secret label={t('adult.pin')} inputMode="numeric" autoComplete="new-password"
            value={pin} onChange={e => setPin(e.target.value)} />
          <Field id="adult-pin-again" secret label={t('adult.pinAgain')} inputMode="numeric" autoComplete="new-password"
            value={again} onChange={e => setAgain(e.target.value)} />
          {again.length >= pin.length && pin !== again && <p className="text-xs text-red-700">{t('adult.pinMismatch')}</p>}
        </fieldset>
      )}
      {alert}
      {error && !app && passkeys && <p className="text-xs text-gray-600">{t('adult.tryApp')}</p>}
      {error && <Link to="/adult-recover" className="block text-sm text-navy-700 underline">{t('adult.newLink')}</Link>}
      {inUse.app && (
        <p className="text-sm font-semibold text-navy-800">
          {t('adult.appReplaces')}{passkeys && !app && ` ${t('adult.appReplacesPasskey')}`}
        </p>
      )}
      {app ? (
        <form className="space-y-3" onSubmit={e => {
          e.preventDefault()
          void run(async () => finished(await finishAuthenticator(ticket, pin, code)))
        }}>
          <ol className="list-decimal pl-5 text-sm text-gray-700 space-y-1">
            {(['appStep1', 'appStep2', 'appStep3'] as const).map(k => <li key={k}>{t(`adult.${k}`)}</li>)}
          </ol>
          <code className="block text-xs bg-navy-50 rounded-lg px-3 py-2 break-all select-all">{app.secret}</code>
          <a href={app.otpauth_uri} className="block text-sm text-navy-700 underline">{t('adult.openApp')}</a>
          <Field id="adult-code" label={t('adult.code')} inputMode="numeric" autoComplete="one-time-code"
            maxLength={6} value={code} onChange={e => setCode(e.target.value)} />
          <button type="submit" className={buttonClass} disabled={busy || !pinReady || code.length !== 6}>
            {busy ? t('adult.busy') : t('adult.confirm')}
          </button>
        </form>
      ) : (
        <div className="space-y-2">
          {passkeys && (
            <>
              <p className="text-sm font-semibold text-navy-800">{t('adult.unlockQuestion')}</p>
              <button type="button" className={buttonClass} disabled={busy || !pinReady}
                onClick={() => void run(async () => finished(await enrolPasskey(ticket, pin, needsPin)))}>
                {busy ? t('adult.busy') : t('adult.unlockYes')}
              </button>
            </>
          )}
          <button type="button" className={passkeys ? plainButtonClass : buttonClass}
            disabled={busy || !pinReady || passkeys === null}
            onClick={() => void run(async () => setApp(await startAuthenticator(ticket, pin, needsPin)))}>
            {passkeys ? t('adult.no') : t('adult.useApp')}
          </button>
        </div>
      )}
    </AdultFrame>
  )
}
