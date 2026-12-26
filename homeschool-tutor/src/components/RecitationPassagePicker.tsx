import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { fetchPassages, type PassageSummary } from '../services/recitationApi'

/**
 * Parent Setup: which Shakespeare passage this child learns by heart in Art &
 * Music. The list is the server's verified catalog for the child's grade
 * (homeschool-api/services/shakespeare_catalog.py); an easier passage may be
 * picked, a harder one is not offered. Empty means the grade's default.
 */
export default function RecitationPassagePicker({ token, grade, value, onChange }: {
  token: string
  grade: string
  value: string
  onChange: (id: string) => void
}) {
  const { t } = useTranslation()
  const [passages, setPassages] = useState<PassageSummary[] | null>(null)
  const [fallback, setFallback] = useState('')
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let live = true
    setFailed(false)
    fetchPassages(token, grade)
      .then((r) => { if (live) { setPassages(r.passages); setFallback(r.default) } })
      .catch(() => { if (live) { setPassages(null); setFailed(true) } })
    return () => { live = false }
  }, [token, grade])

  const id = `recitation-${grade}`
  const chosen = passages?.find((p) => p.id === (value || fallback))
  const speeches = passages?.filter((p) => p.kind !== 'sonnet') ?? []
  const sonnets = passages?.filter((p) => p.kind === 'sonnet') ?? []
  // Only an https link is ever rendered, whatever the server sent.
  const fullText = chosen?.sources?.find((src) => /^https:\/\//.test(src.url))
  return (
    <div className="mt-3 rounded-xl border border-sage-200 bg-parchment-50 p-3" data-testid="recitation-picker">
      <label htmlFor={id} className="text-sm font-medium text-gray-700">{t('recitation.pickerLabel')}</label>
      <p className="mt-0.5 text-xs text-gray-500">{t('recitation.pickerHint')}</p>
      {failed ? (
        <p className="mt-2 text-xs text-red-600">{t('recitation.pickerFailed')}</p>
      ) : (
        <select
          id={id} value={value} disabled={!passages}
          onChange={(e) => onChange(e.target.value)}
          className="mt-2 w-full min-w-0 max-w-full overflow-hidden text-ellipsis rounded-lg border border-gray-300 bg-white px-2 py-2 text-sm"
        >
          <option value="">{t('recitation.pickerDefault')}</option>
          {speeches.length > 0 && (
            <optgroup label={t('recitation.pickerGroupPlays')}>
              {speeches.map((p) => (
                <option key={p.id} value={p.id}>{t('recitation.pickerOption', { title: p.title, play: p.play })}</option>
              ))}
            </optgroup>
          )}
          {sonnets.length > 0 && (
            <optgroup label={t('recitation.pickerGroupSonnets')}>
              {sonnets.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
            </optgroup>
          )}
        </select>
      )}
      {chosen && (
        <p className="mt-2 text-xs text-gray-600 [overflow-wrap:anywhere]">
          {chosen.kind === 'sonnet'
            ? t('recitation.pickerChosenSonnet', { number: chosen.scene, lines: chosen.lines })
            : t('recitation.pickerChosen', { speaker: chosen.speaker, play: chosen.play, act: chosen.act, scene: chosen.scene, lines: chosen.lines })}
          {chosen.note ? ` ${chosen.note}` : ''}
          {fullText && (
            <>
              {' '}
              <a href={fullText.url} target="_blank" rel="noopener noreferrer" className="text-sage-700 underline">
                {t(chosen.kind === 'sonnet' ? 'recitation.pickerReadSonnet' : 'recitation.pickerReadScene')}
              </a>
            </>
          )}
        </p>
      )}
    </div>
  )
}
