// Opt-in lesson saving: which parts of a lesson are saved, and when.
//
// Nothing is saved unless the parent turned on "Keep this child's lesson
// conversations" (SessionConfig.save_lesson_conversations, off by default).
// This module is the app's half; the server reads the SAVED setting on every
// save and refuses otherwise (routers/transcripts.py), so the check here only
// avoids sending a request the server would refuse. The public demo saves
// nothing and has no copy of this module.
//
// A lesson is saved one subject at a time: when the child moves to the next
// subject, and once more when the session ends. Only what the child and Bede
// said is saved, never system notes, the opener sentinel, or the streaming
// placeholder. See docs/DATA_RETENTION.md.

import type { SessionConfig } from '../types'
import type { TranscriptMessage } from '../services/api'

/** The roles whose sessions are saved: a parent's own session and a child's.
 *  An educator's session is not, since it is bound to a campus learner. */
export const SAVING_ROLES = ['parent', 'child'] as const

export function savingEnabled(
  config: Pick<SessionConfig, 'save_lesson_conversations'> | null | undefined,
  role: string | null | undefined,
): boolean {
  return config?.save_lesson_conversations === true
    && (SAVING_ROLES as readonly string[]).includes(role ?? '')
}

/** Silent turns the app sends that are not something anyone said. */
const SENTINELS = new Set(['[START]', '[CONTINUE]'])

interface SegmentMessage {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  timestamp: Date | string
  visualAid?: { title: string; creator: string; year: string }
  private?: boolean
}

function iso(value: Date | string): string {
  const d = value instanceof Date ? value : new Date(value)
  return Number.isNaN(d.getTime()) ? new Date().toISOString() : d.toISOString()
}

/** The messages from index `from` onward that are worth keeping, in the
 *  shape the save route takes. */
export function segmentMessages(msgs: readonly SegmentMessage[], from: number): TranscriptMessage[] {
  const start = from > msgs.length || from < 0 ? 0 : from
  const out: TranscriptMessage[] = []
  for (const m of msgs.slice(start)) {
    if (m.role !== 'user' && m.role !== 'assistant') continue
    if (m.id === 'streaming-response' || m.private) continue
    const content = m.visualAid
      ? `[Showed a picture: "${m.visualAid.title}" by ${m.visualAid.creator} (${m.visualAid.year})]`
      : m.content.trim()
    if (!content || SENTINELS.has(content)) continue
    out.push({ role: m.role, content, timestamp: iso(m.timestamp) })
  }
  return out
}
