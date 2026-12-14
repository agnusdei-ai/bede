import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { useTranslation } from 'react-i18next'
import AdultFrame, { Field, adultErrorKey, buttonClass, plainButtonClass } from '../components/AdultFrame'
import { emailSetupLink, fetchAdultStatus, recover, type AdultStatus } from '../services/adultAuth'
import { webauthnSupported } from '../services/webauthn'

const COMMAND = 'docker compose exec api python -m scripts.adult_enrol_link'
type Factor = 'fingerprint' | 'code' | 'kit'

/** What you still have, stated as facts. Also where first setup begins. */
export default function AdultRecover() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [status, setStatus] = useState<AdultStatus | null | undefined>(undefined)
  const [pin, setPin] = useState('')
  const [factor, setFactor] = useState<Factor | null>(null)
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
  const choices: [Factor, string][] = [
    ...(status?.methods.includes('passkey') && webauthnSupported()
      ? [['fingerprint', t('adult.haveFingerprint')] as [Factor, string]] : []),
    ['code', t('adult.haveCode')],
    ['kit', t('adult.haveKit')],
  ]

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    void run(async () => {
      const url = await recover(pin, factor === 'code' ? { code: value }
        : factor === 'kit' ? { recovery_kit: value } : { fingerprint: true })
      navigate(`/adult-enroll#${url.split('#')[1] ?? ''}`)
    })
  }

  return (
    <AdultFrame title={enrolled ? t('adult.recoverTitle') : t('adult.title')}>
      {enrolled && (
        <form className="space-y-3" onSubmit={submit}>
          <p className="text-sm text-gray-700">{t('adult.recoverHelp')}</p>
          <Field id="adult-pin" secret label={t('adult.pin')} inputMode="numeric" autoComplete="off"
            value={pin} onChange={e => setPin(e.target.value)} />
          <div className="flex flex-col gap-2">
            {choices.map(([key, label]) => (
              <label key={key} className="flex items-center gap-2 text-sm text-gray-800">
                <input type="radio" name="factor" checked={factor === key}
                  onChange={() => { setFactor(key); setValue('') }} />
                {label}
              </label>
            ))}
          </div>
          {(factor === 'code' || factor === 'kit') && (
            <Field id="adult-factor" autoComplete="off" value={value} onChange={e => setValue(e.target.value)}
              label={factor === 'code' ? t('adult.code') : t('adult.kitField')} />
          )}
          <button type="submit" className={buttonClass}
            disabled={busy || !pin || !factor || (factor !== 'fingerprint' && !value)}>
            {busy ? t('adult.busy') : t('adult.continue')}
          </button>
        </form>
      )}
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {status?.email_recovery && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-navy-800">{t('adult.emailTitle')}</h2>
          {sent
            ? <p role="status" className="text-sm text-sage-800">{t('adult.emailSent')}</p>
            : <button type="button" className={plainButtonClass} disabled={busy}
                onClick={() => void run(async () => { await emailSetupLink(); setSent(true) })}>
                {t('adult.emailButton')}
              </button>}
        </section>
      )}
      <section className="space-y-2">
        <h2 className="text-sm font-semibold text-navy-800">{enrolled ? t('adult.forgotTitle') : t('adult.computerTitle')}</h2>
        <p className="text-xs text-gray-600">{t('adult.computerHelp')}</p>
        <code className="block text-xs bg-navy-50 rounded-lg px-3 py-2 break-all select-all">{COMMAND}</code>
      </section>
      {back}
    </AdultFrame>
  )
}
