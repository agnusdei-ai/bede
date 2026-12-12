import { useEffect, useState } from 'react'
import { fetchComposerRecording, type ComposerRecording } from './api'

/** Today on this device's own calendar, YYYY-MM-DD (never the UTC date). */
function localIsoDate(now: Date = new Date()): string {
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${m}-${d}`
}

/**
 * This week's free recording for the Art & Music composer work, or null. The
 * app's hook, for the demo: asked only while Art & Music is the open subject.
 * The server picks the work from the visitor's own session, so the link and
 * Bede's lesson name the same piece. Any failure reads as null (nothing shows).
 */
export function useComposerRecording(
  enabled: boolean, token: string | null, grade: string,
): ComposerRecording | null {
  const [recording, setRecording] = useState<ComposerRecording | null>(null)
  const today = localIsoDate()
  useEffect(() => {
    if (!enabled || !token) { setRecording(null); return }
    let cancelled = false
    void fetchComposerRecording(token, grade, today).then((r) => { if (!cancelled) setRecording(r) })
    return () => { cancelled = true }
  }, [enabled, token, grade, today])
  return recording
}
