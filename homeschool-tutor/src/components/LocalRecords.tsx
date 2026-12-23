import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { reviewLocalRecords } from '../services/api'

export default function LocalRecords({ token }: { token: string }) {
  const { t } = useTranslation()
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState('')
  const [error, setError] = useState('')

  async function review() {
    setBusy(true)
    setResult('')
    setError('')
    try {
      const records = await reviewLocalRecords(token, name.trim())
      if (Object.values(records.counts).some(n => n > 0)) {
        setResult(JSON.stringify(records, null, 2))
      } else {
        setError(t('localRecords.empty'))
      }
    } catch {
      setError(t('localRecords.error'))
    } finally {
      setBusy(false)
    }
  }

  function download() {
    const link = document.createElement('a')
    const url = URL.createObjectURL(new Blob([result], { type: 'application/json' }))
    link.href = url
    link.download = 'bede-records.json'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  return (
    <section className="space-y-3 text-sm text-gray-700">
      <h3 className="font-semibold">{t('localRecords.title')}</h3>
      <p>{t('localRecords.notice')}</p>
      <label className="block">{t('localRecords.name')}
        <input className="block w-full rounded-lg border p-2" autoComplete="off"
          disabled={busy} value={name} maxLength={256}
          onChange={e => { setName(e.target.value); setResult(''); setError('') }} />
      </label>
      <button type="button" className="font-medium underline disabled:opacity-50"
        disabled={busy || !name.trim()} onClick={review}>{t('localRecords.view')}</button>
      {error && <p role="alert">{error}</p>}
      {result && <>
        <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-gray-50 p-3">{result}</pre>
        <div className="flex flex-wrap gap-4">
          <button type="button" className="underline" onClick={download}>{t('localRecords.download')}</button>
          <button type="button" className="underline" onClick={() => { setName(''); setResult('') }}>{t('localRecords.clear')}</button>
        </div>
      </>}
    </section>
  )
}
