import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { Plus, Trash2 } from 'lucide-react'

import type { OratorPassage } from '../types'

/** As many as the server keeps (services/orators_studio.py MAX_PARENT_PASSAGES). */
export const MAX_ORATOR_PASSAGES = 6

/**
 * Parent Setup: passages a parent pastes for this student to rehearse in
 * Orator's Studio. A scene is written with each speech starting "NAME:". A
 * prayer or Scripture is marked, so Bede never checks its words or records
 * it. The server cleans what is saved; nothing here reaches a prompt.
 */
export default function OratorPassagesEditor({ value, onChange }: {
  value: OratorPassage[]
  onChange: (next: OratorPassage[]) => void
}) {
  const { t } = useTranslation()
  const base = useId()
  const update = (i: number, patch: Partial<OratorPassage>) =>
    onChange(value.map((p, k) => (k === i ? { ...p, ...patch } : p)))

  return (
    <div className="mt-3 rounded-xl border border-gray-200 bg-white p-3" data-testid="orator-passages-editor">
      <p className="text-sm font-medium text-gray-700">{t('oratorsStudio.setupTitle')}</p>
      <p className="mt-0.5 text-xs text-gray-500">{t('oratorsStudio.setupHint')}</p>
      {value.map((p, i) => (
        <div key={i} className="mt-3 space-y-2 rounded-lg border border-gray-100 bg-gray-50 p-2">
          <label htmlFor={`${base}-title-${i}`} className="block text-xs font-medium text-gray-700">{t('oratorsStudio.setupTitleLabel')}</label>
          <input
            id={`${base}-title-${i}`} value={p.title} maxLength={80}
            onChange={(e) => update(i, { title: e.target.value })}
            className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
          />
          <label htmlFor={`${base}-text-${i}`} className="block text-xs font-medium text-gray-700">{t('oratorsStudio.setupTextLabel')}</label>
          <textarea
            id={`${base}-text-${i}`} value={p.text} maxLength={4000} rows={5}
            onChange={(e) => update(i, { text: e.target.value })}
            className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm"
          />
          <label className="flex min-h-[44px] items-center gap-2 text-sm text-gray-700">
            <input
              type="checkbox" checked={p.kind === 'prayer_or_scripture'}
              onChange={(e) => update(i, { kind: e.target.checked ? 'prayer_or_scripture' : 'recitation' })}
              className="h-5 w-5"
            />
            {t('oratorsStudio.setupFaith')}
          </label>
          <button
            type="button" onClick={() => onChange(value.filter((_, k) => k !== i))}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-lg px-2 text-sm text-gray-600 hover:bg-gray-100"
          >
            <Trash2 size={14} aria-hidden="true" /> {t('oratorsStudio.setupRemove')}
          </button>
        </div>
      ))}
      {value.length < MAX_ORATOR_PASSAGES ? (
        <button
          type="button" onClick={() => onChange([...value, { title: '', text: '', kind: 'recitation' }])}
          className="mt-3 inline-flex min-h-[44px] items-center gap-1.5 rounded-lg border border-navy-300 bg-white px-3 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50"
        >
          <Plus size={14} aria-hidden="true" /> {t('oratorsStudio.setupAdd')}
        </button>
      ) : (
        <p className="mt-2 text-xs text-gray-500">{t('oratorsStudio.setupLimit')}</p>
      )}
    </div>
  )
}
