// Saves a lesson one subject at a time, only when the parent opted in
// (utils/lessonSaving.ts). Mounted once by TutorSession.tsx.
//
// When the child moves on, the subject just finished is saved (the store's
// subjectsCompleted grows). The returned `flush` saves whatever is left; the
// session's end calls it before signing out. Each message is saved once:
// `savedUpTo` moves past everything already sent, so the end-of-session
// flush and the subject-change save never send the same lines twice.

import { useCallback, useEffect, useRef } from 'react'
import { useSessionStore } from '../store/sessionStore'
import { saveLessonConversation } from '../services/api'
import { logDebug } from './debugBus'
import { savingEnabled, segmentMessages } from '../utils/lessonSaving'

export function useLessonSaving(): (subjects: string[]) => void {
  const savedUpTo = useRef(0)
  const segmentStartedAt = useRef(Date.now())

  const flush = useCallback((subjects: string[]) => {
    const { token, role, sessionConfig, displayMessages } = useSessionStore.getState()
    const from = savedUpTo.current
    savedUpTo.current = displayMessages.length
    const startedAt = segmentStartedAt.current
    segmentStartedAt.current = Date.now()
    if (!token || !sessionConfig || !savingEnabled(sessionConfig, role)) return
    const messages = segmentMessages(displayMessages, from)
    if (messages.length === 0) return
    void saveLessonConversation(
      token, sessionConfig.student_name, subjects, (Date.now() - startedAt) / 60000, messages,
    ).then((ok) => { if (!ok) logDebug('[lesson-saving] save not accepted (saving off, or offline)') })
  }, [])

  const completedCount = useSessionStore((s) => s.subjectsCompleted.length)
  const previousCount = useRef(completedCount)
  useEffect(() => {
    if (completedCount > previousCount.current) {
      const done = useSessionStore.getState().subjectsCompleted
      flush([done[done.length - 1]])
    }
    previousCount.current = completedCount
  }, [completedCount, flush])

  return flush
}
