// Runs as each subject is left. It always saves where the subject stopped
// (saveLessonPlace), and saves the conversation too only when the parent opted
// in (utils/lessonSaving.ts). Mounted once by TutorSession.tsx.
//
// When the child moves on, the subject just finished is saved (the store's
// subjectsCompleted grows). The returned `flush` saves whatever is left; the
// session's end calls it before signing out. Each message is saved once:
// `savedUpTo` moves past everything already sent, so the end-of-session
// flush and the subject-change save never send the same lines twice.

import { useCallback, useEffect, useRef } from 'react'
import { useSessionStore } from '../store/sessionStore'
import { saveLessonConversation, saveLessonPlace } from '../services/api'
import { logDebug } from './debugBus'
import { SAVING_ROLES, savingEnabled, segmentMessages } from '../utils/lessonSaving'

// The open lesson's save, for the one sign-out that happens above the lesson
// screen: AppShell's 30-minute idle sign-out (owner direction 2026-11-29: it
// saves too). logout() clears the messages, so AppShell calls this first.
let activeFlush: (() => void) | null = null

/** Saves whatever the open lesson has not saved yet. No lesson open: nothing. */
export function flushActiveLesson(): void {
  activeFlush?.()
}

export function useLessonSaving(): (subjects: string[]) => Promise<unknown> {
  const savedUpTo = useRef(0)
  const segmentStartedAt = useRef(Date.now())
  // Every place save still on its way. The parent's summary waits for them, so
  // its note is written after them and is the one that stands.
  const placeSaves = useRef<Promise<unknown>>(Promise.resolve())

  const flush = useCallback((subjects: string[]) => {
    const { token, role, sessionConfig, displayMessages } = useSessionStore.getState()
    const from = savedUpTo.current
    // The next subject's opener may already be streaming (the chat's effect
    // runs before this one); it belongs to the next segment.
    const streaming = displayMessages.findIndex((m) => m.id === 'streaming-response')
    savedUpTo.current = streaming >= 0 ? streaming : displayMessages.length
    const startedAt = segmentStartedAt.current
    segmentStartedAt.current = Date.now()
    if (!token || !sessionConfig || !(SAVING_ROLES as readonly string[]).includes(role ?? '')) return placeSaves.current
    const messages = segmentMessages(displayMessages, from)
    if (messages.length === 0) return placeSaves.current
    // The conversation goes first: browsers cap keepalive requests in flight
    // together, and the parent's saved copy must not be the one refused.
    if (savingEnabled(sessionConfig, role)) {
      void saveLessonConversation(
        token, sessionConfig.student_name, subjects, (Date.now() - startedAt) / 60000, messages,
      ).then((ok) => { if (!ok) logDebug('[lesson-saving] save not accepted (saving off, or offline)') })
    }
    // A visit where the child said nothing leaves the earlier place standing.
    // Error cards are the app talking, and a faith card's question is not the
    // lesson's: both still go, marked, so the server can check the whole visit.
    const lesson = displayMessages.slice(from > displayMessages.length ? 0 : from).flatMap((m) => {
      const aside = m.tool === 'error' || m.tool === 'connect_to_faith'
      return segmentMessages([m], 0).map((line) => (aside ? { ...line, aside } : line))
    })
    if (subjects[0] && lesson.some((m) => m.role === 'user')) {
      const save = saveLessonPlace(token, sessionConfig.student_name, subjects[0], lesson)
        .then((ok) => { if (!ok) logDebug('[lesson-place] not saved (offline, or refused)') })
      placeSaves.current = Promise.all([placeSaves.current, save])
    }
    return placeSaves.current
  }, [])

  useEffect(() => {
    const own = () => flush([useSessionStore.getState().currentSubject])
    activeFlush = own
    return () => { if (activeFlush === own) activeFlush = null }
  }, [flush])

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
