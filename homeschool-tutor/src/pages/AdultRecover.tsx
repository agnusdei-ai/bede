import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { useTranslation } from 'react-i18next'
import AdultFrame, { Field, adultErrorKey, buttonClass, plainButtonClass } from '../components/AdultFrame'
import { emailSetupLink, fetchAdultStatus, recover, type AdultStatus } from '../services/adultAuth'
import { webauthnSupported } from '../services/webauthn'

const COMMAND = 'docker compose exec api python -m scripts.adult_enrol_link'
type Factor = 'fingerprint' | 'code' | 'kit'
type Step = 'pin' | 'have' | 'form' | 'help'

/** One plain question at a time, ending in something the person can do.
 *  Also where first setup begins, which goes straight to the help step. */
export default function AdultRecover() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [status, setStatus] = useState<AdultStatus | null | undefined>(undefined)
  const [trail, setTrail] = useState<Step[]>(['pin'])
  const [pin, setPin] = useState('')
  const [factor, setFactor] = useState<Factor>('code')
  const [value, setValue] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [sent, setSent] = useState(false)

  useEffect(() => { void fetchAdultStatus().then(setStatus) }, [])

  const run = async (work: () => Promise<void>) => {
    setError('')
    setBusy(true)
    try {
      await work()
    } catch (err) {
      setError(t(adultErrorKey(err)))
    } finally {
      setBusy(false)
    }
  }

  const back = <Link to="/" className="block text-center text-sm text-navy-700 underline">{t('adult.back')}</Link>
  if (status === undefined) return <AdultFrame title={t('adult.title')}>{back}</AdultFrame>

  const enrolled = !!status?.enrolled
  const step: Step = enrolled ? trail[trail.length - 1] : 'help'
  const go = (next: Step) => { setError(''); setTrail([...trail, next]) }
  const previous = trail.length > 1 && (
    <button type="button" className="block w-full text-center text-sm text-navy-700 underline"
      onClick={() => { setError(''); setTrail(trail.slice(0, -1)) }}>
      {t('adult.goBack')}
    </button>
  )
  const have = (next: Factor) => { setFactor(next); setValue(''); go('form') }

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    void run(async () => {
      const url = await recover(pin, factor === 'code' ? { code: value }
        : factor === 'kit' ? { recovery_kit: value } : { fingerprint: true })
      navigate(`/adult-enroll#${url.split('#')[1] ?? ''}`)
    })
  }

  return (
    <AdultFrame title={enrolled ? t(step === 'help' ? 'adult.helpTitle' : 'adult.recoverTitle') : t('adult.title')}>
      {step === 'pin' && (
        <div className="space-y-2">
          <p className="text-sm font-semibold text-navy-800">{t('adult.rememberPin')}</p>
          <button type="button" className={buttonClass} onClick={() => go('have')}>{t('adult.yes')}</button>
          <button type="button" className={plainButtonClass} onClick={() => go('help')}>{t('adult.no')}</button>
        </div>
      )}
      {step === 'have' && (
        <div className="space-y-2">
          <p className="text-sm font-semibold text-navy-800">{t('adult.whatHave')}</p>
          {status?.methods.includes('passkey') && webauthnSupported() && (
            <button type="button" className={plainButtonClass} onClick={() => have('fingerprint')}>{t('adult.haveFingerprint')}</button>
          )}
          {status?.methods.includes('authenticator_and_pin') && (
            <button type="button" className={plainButtonClass} onClick={() => have('code')}>{t('adult.haveCode')}</button>
          )}
          <button type="button" className={plainButtonClass} onClick={() => have('kit')}>{t('adult.haveKit')}</button>
          <button type="button" className={plainButtonClass} onClick={() => go('help')}>{t('adult.haveNone')}</button>
        </div>
      )}
      {step === 'form' && (
        <form className="space-y-3" onSubmit={submit}>
          <p className="text-sm text-gray-700">{t('adult.enterBoth')}</p>
          <Field id="adult-pin" secret label={t('adult.pin')} inputMode="numeric" autoComplete="off"
            value={pin} onChange={e => setPin(e.target.value)} />
          {factor !== 'fingerprint' && (
            <>
              <Field id="adult-factor" autoComplete="off" value={value} onChange={e => setValue(e.target.value)}
                label={factor === 'code' ? t('adult.code') : t('adult.kitField')} />
              <p className="text-xs text-gray-600">{t(factor === 'code' ? 'adult.codeTip' : 'adult.kitTip')}</p>
            </>
          )}
          <button type="submit" className={buttonClass}
            disabled={busy || !pin || (factor !== 'fingerprint' && !value)}>
            {busy ? t('adult.busy') : t('adult.continue')}
          </button>
        </form>
      )}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {step === 'form' && error && (
        <button type="button" className={plainButtonClass} onClick={() => go('help')}>{t('adult.helpTitle')}</button>
      )}
      {step === 'help' && (
        <>
          {status?.email_recovery && (
            <section>
              {sent
                ? <p role="status" className="text-sm text-sage-800">{t('adult.emailSent')}</p>
                : <button type="button" className={buttonClass} disabled={busy}
                    onClick={() => void run(async () => { await emailSetupLink(); setSent(true) })}>
                    {t('adult.emailButton')}
                  </button>}
            </section>
          )}
          <ol className="list-decimal pl-5 text-sm text-gray-700 space-y-1">
            {(['helpStep1', 'helpStep2', 'helpStep3'] as const).map(k => <li key={k}>{t(`adult.${k}`)}</li>)}
          </ol>
          <p className="text-xs text-gray-600">{t('adult.helpNote')}</p>
          <details className="text-xs text-gray-600">
            <summary>{t('adult.technical')}</summary>
            <code className="block mt-1 bg-navy-50 rounded-lg px-3 py-2 break-all select-all">{COMMAND}</code>
          </details>
        </>
      )}
      {previous}
      {back}
    </AdultFrame>
  )
}
