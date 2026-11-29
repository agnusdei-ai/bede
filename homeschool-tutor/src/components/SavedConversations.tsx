/**
 * Saved lesson conversations, for the parent to read (Progress page).
 *
 * Conversations exist only for a child whose parent turned on "Keep this
 * child's lesson conversations" in Setup (SessionConfig.
 * save_lesson_conversations, off by default), and each one is deleted
 * automatically after the retention window the server reports. The card is
 * absent for a child with saving off and nothing saved, which is every child
 * until a parent opts in. Reading is parent-only on the server; deleting
 * needs a current elevation, which ElevationPrompt asks for on its own.
 *
 * Nothing here scores, rates or summarizes the child. It shows what was said,
 * in order, and nothing derived from it.
 */
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { MessagesSquare, Trash2 } from 'lucide-react'

import {
  deleteAllSavedConversations,
  deleteSavedConversation,
  fetchSavedConversation,
  fetchSavedConversations,
  type SavedConversation,
  type SavedConversationList,
} from '../services/api'
import { SUBJECT_MAP } from '../types'
import type { Subject } from '../types'

function subjectLabels(subjects: string[] | undefined): string {
  return (subjects ?? [])
    .map((s) => SUBJECT_MAP[s as Subject]?.label ?? s)
    .join(', ')
}

export default function SavedConversations({ token, studentName }: { token: string; studentName: string }) {
  const { t, i18n } = useTranslation()
  const [list, setList] = useState<SavedConversationList | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState<SavedConversation | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setList(await fetchSavedConversations(token, studentName))
      setError(null)
    } catch {
      setError(t('savedConversations.loadError'))
    }
  }, [token, studentName, t])

  useEffect(() => { void load() }, [load])

  if (error) {
    return (
      <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-6">
        <p className="text-xs text-gray-500">{error}</p>
      </div>
    )
  }
  if (!list) return null
  if (!list.saving_on && list.transcripts.length === 0) return null

  const date = (iso?: string) => {
    if (!iso) return ''
    const d = new Date(iso)
    return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(i18n.language)
  }

  const read = async (id: number) => {
    if (open?.id === id) { setOpen(null); return }
    try {
      setOpen(await fetchSavedConversation(token, studentName, id))
    } catch {
      setError(t('savedConversations.loadError'))
    }
  }

  const remove = async (id: number) => {
    if (!window.confirm(t('savedConversations.deleteConfirm'))) return
    setBusy(true)
    try {
      await deleteSavedConversation(token, studentName, id)
      if (open?.id === id) setOpen(null)
      await load()
    } catch {
      window.alert(t('savedConversations.deleteError'))
    } finally {
      setBusy(false)
    }
  }

  const removeAll = async () => {
    if (!window.confirm(t('savedConversations.deleteAllConfirm', { student: studentName }))) return
    setBusy(true)
    try {
      await deleteAllSavedConversations(token, studentName)
      setOpen(null)
      await load()
    } catch {
      window.alert(t('savedConversations.deleteError'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="bg-white rounded-2xl border border-sage-100 shadow-sm p-6" data-testid="saved-conversations">
      <h2 className="mb-1 flex items-center gap-1.5 text-sm font-semibold text-gray-700">
        <MessagesSquare size={15} className="flex-shrink-0 text-navy-500" />
        {t('savedConversations.title')}
      </h2>
      <p className="mb-3 text-xs text-gray-500">
        {t('savedConversations.intro', { days: list.retention_days })}
      </p>
      {!list.saving_on && (
        <p className="mb-3 text-xs text-gray-500">{t('savedConversations.offWithSaved', { student: studentName })}</p>
      )}
      {list.transcripts.length === 0 ? (
        <p className="text-xs text-gray-500">{t('savedConversations.empty')}</p>
      ) : (
        <ul>
          {list.transcripts.map((c) => (
            <li key={c.id} className="border-t border-gray-100 py-2 first:border-t-0">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <span className="text-xs font-semibold text-navy-700">
                  {date(c.session_date)}{c.subjects?.length ? ` · ${subjectLabels(c.subjects)}` : ''}
                </span>
                <span className="text-xs text-gray-500">
                  {t('savedConversations.messages', { count: c.message_count ?? 0 })}
                  {' · '}
                  {t('savedConversations.expires', { date: date(c.expires_on) })}
                </span>
              </div>
              <div className="mt-1 flex gap-3">
                <button type="button" className="text-xs text-navy-600 underline min-h-[44px]"
                  onClick={() => void read(c.id)} disabled={c._corrupt}>
                  {open?.id === c.id ? t('savedConversations.hide') : t('savedConversations.read')}
                </button>
                <button type="button" className="text-xs text-madder-700 underline min-h-[44px]"
                  onClick={() => void remove(c.id)} disabled={busy}>
                  {t('savedConversations.delete')}
                </button>
              </div>
              {open?.id === c.id && (
                <ol className="mt-2 space-y-2" data-testid="saved-conversation-messages">
                  {open.messages.map((m, i) => (
                    <li key={i} className="text-sm leading-relaxed">
                      <span className="font-semibold text-gray-700">
                        {m.role === 'user' ? studentName : t('savedConversations.bede')}:
                      </span>{' '}
                      <span className="whitespace-pre-wrap text-gray-800">{m.content}</span>
                    </li>
                  ))}
                </ol>
              )}
            </li>
          ))}
        </ul>
      )}
      {list.transcripts.length > 0 && (
        <button type="button" onClick={() => void removeAll()} disabled={busy}
          className="mt-3 inline-flex items-center gap-1 text-xs text-madder-700 underline min-h-[44px]">
          <Trash2 size={13} /> {t('savedConversations.deleteAll')}
        </button>
      )}
    </div>
  )
}
