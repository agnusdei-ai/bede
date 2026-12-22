import { useEffect, useState } from 'react'
import { fetchComposerRecording, type ComposerRecording } from '../services/api'
import { localIsoDate } from '../utils/localDate'

/**
 * This week's free recording for the Art & Music composer work, or null.
 * Asked only while Art & Music is the open subject, once per grade/term/day.
 * A failure, an older server, or an installation that keeps everything on this
 * computer all read as null, so nothing shows and nothing breaks.
 */
export function useComposerRecording(
  enabled: boolean,
  token: string | null,
  grade: string | undefined,
  currentTerm: number | undefined,
  termSchedule: string | undefined,
): ComposerRecording | null {
  const [recording, setRecording] = useState<ComposerRecording | null>(null)
  const today = localIsoDate()
  useEffect(() => {
    if (!enabled || !token || !grade) { setRecording(null); return }
    let cancelled = false
    void fetchComposerRecording(token, grade, currentTerm ?? 1, termSchedule ?? 'trimester', today)
      .then((r) => { if (!cancelled) setRecording(r) })
    return () => { cancelled = true }
  }, [enabled, token, grade, currentTerm, termSchedule, today])
  return recording
}
