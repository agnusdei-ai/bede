import { useState } from 'react'
import { Link } from 'react-router'
import { useTranslation } from 'react-i18next'
import { Field, adultErrorKey, buttonClass, plainButtonClass } from './AdultFrame'
import { signInWithCode, signInWithPasskey, type AdultStatus } from '../services/adultAuth'
import { unlockSpeechForSession } from '../hooks/useTextToSpeech'
import { webauthnSupported } from '../services/webauthn'

/** The parent tab once passwordless sign-in is set up: no password field. */
export default function AdultSignIn({ status, locale, onSignedIn }: {
  status: AdultStatus
  locale: string
  onSignedIn: (token: string) => void
}) {
  const { t } = useTranslation()
  const passkey = status.methods.includes('passkey') && webauthnSupported()
  const appSetUp = status.methods.includes('authenticator_and_pin')
  const [useApp, setUseApp] = useState(false)
  const [pin, setPin] = useState('')
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const run = async (signIn: () => Promise<string>) => {
    // Before any await, so Bede's voice may play later (useTextToSpeech).
    unlockSpeechForSession()
    setError('')
    setBusy(true)
    try {
      onSignedIn(await signIn())
    } catch (err) {
      setError(t(adultErrorKey(err)))
    } finally {
      setBusy(false)
    }
  }

  const showApp = appSetUp && (useApp || !passkey)
  const showPasskey = passkey && !showApp

  return (
    <div className="space-y-4">
      {showPasskey && (
        <>
          <button type="button" className={buttonClass} disabled={busy}
            onClick={() => void run(() => signInWithPasskey(locale))}>
            {busy ? t('adult.busy') : t('adult.signIn')}
          </button>
          <p className="text-center text-xs text-gray-600">{t('adult.passkeyHint')}</p>
        </>
      )}
      {showPasskey && appSetUp && (
        <button type="button" className={plainButtonClass} onClick={() => setUseApp(true)}>{t('adult.otherWay')}</button>
      )}
      {showApp && (
        <form className="space-y-3" onSubmit={e => { e.preventDefault(); void run(() => signInWithCode(pin, code, locale)) }}>
          <Field id="adult-pin" secret label={t('adult.pin')} inputMode="numeric" autoComplete="off"
            value={pin} onChange={e => setPin(e.target.value)} />
          <Field id="adult-code" label={t('adult.code')} inputMode="numeric" autoComplete="one-time-code"
            maxLength={6} value={code} onChange={e => setCode(e.target.value)} />
          <button type="submit" className={buttonClass}
            disabled={busy || !pin || code.length !== 6}>{t('adult.signIn')}</button>
          {passkey && (
            <button type="button" className={plainButtonClass} onClick={() => setUseApp(false)}>{t('adult.usePasskey')}</button>
          )}
        </form>
      )}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      <Link to="/adult-recover" className="block text-center text-sm text-navy-700 underline">{t('adult.cannot')}</Link>
    </div>
  )
}
