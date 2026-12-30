import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import QrCode from './QrCode'

/** How a new authenticator app gets its key: scan the code. The long key to
 *  type stays off the page until someone who can't scan asks for it. */
export default function AuthenticatorKey({ secret, uri }: { secret: string; uri: string }) {
  const { t } = useTranslation()
  const [typing, setTyping] = useState(false)
  return (
    <div className="space-y-3">
      <ol className="list-decimal pl-5 text-sm text-gray-700 space-y-1">
        {(['appStep1', 'appStep2', 'appStep3'] as const).map(k => <li key={k}>{t(`adult.${k}`)}</li>)}
      </ol>
      <QrCode text={uri} label={t('adult.appQr')} />
      <a href={uri} className="block py-1 text-sm text-navy-700 underline touch:py-3">{t('adult.openApp')}</a>
      <button type="button" aria-expanded={typing} onClick={() => setTyping(v => !v)}
        className="block py-1 text-left text-sm text-navy-700 underline touch:min-h-[44px]">
        {t('adult.cantScan')}
      </button>
      {typing && (
        <div className="space-y-1">
          <p className="text-sm text-gray-700">{t('adult.typeKey')}</p>
          <code className="block text-xs bg-navy-50 rounded-lg px-3 py-2 break-all select-all">{secret}</code>
        </div>
      )}
    </div>
  )
}
