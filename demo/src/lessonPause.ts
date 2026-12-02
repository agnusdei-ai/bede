/**
 * The lesson's paused state: what Bede and the server agree on.
 *
 * A child can ask Bede to pause (the Pause button, or by saying or typing
 * "wait", "give me a minute", "espérame tantito"…). While paused, nothing is
 * Bede-initiated: no idle [CONTINUE] turn, no Voice-on mic auto-start, no mic
 * prewarm. The pause ends only on the child's own action: tapping the same
 * button again (now labelled Resume), sending a message, or pressing the
 * mic. Resume sends nothing and starts nothing: Bede neither speaks nor
 * listens until the child does (owner ruling 2026-12-02). The mandatory hourly break, the session cap and the idle logouts
 * are untouched: a pause is time on the clock like any other.
 *
 * The server recognizes a spoken or typed request (homeschool-api's
 * services/pause_request.py) and answers with one line and a
 * `{"type": "pause"}` chunk. Mirrored in homeschool-tutor/src/utils/lessonPause.ts;
 * this file's lessonPause.test.ts asserts the two agree and
 * homeschool-api/tests/test_pause_request.py that both match the server.
 */

/** The stream chunk type the server sends after its acknowledgment. */
export const PAUSE_CHUNK_TYPE = 'pause'

/**
 * The one Pause / Resume button: always labelled in words (an icon alone
 * was easy to miss on a phone), at least 44 px, and the same element in both
 * states so focus stays on it. Sage, never the mic's navy or the paused
 * notice's amber.
 */
export function pauseToggleClass(paused: boolean): string {
  return 'min-h-[44px] min-w-[44px] shrink-0 inline-flex items-center justify-center gap-1.5 px-3 rounded-lg '
    + 'text-sm font-semibold transition-colors disabled:opacity-40 focus-visible:outline-none focus-visible:ring-2 '
    + 'focus-visible:ring-sage-400 focus-visible:ring-offset-1 '
    + (paused ? 'bg-sage-700 text-white hover:bg-sage-800' : 'bg-sage-100 text-sage-900 hover:bg-sage-200')
}

/**
 * The paused notice above the chat row. Its live region is always on the
 * page (empty when not paused) so a screen reader hears the change; it
 * wraps like any sentence, and it is amber, a colour the mic never uses.
 * Kept to one short sentence in small text: at 200% text on a phone a
 * longer one pushed Send off the screen (measured in Chromium).
 */
export function pausedNoticeClass(shown: boolean): string {
  return shown ? 'mb-2 short:mb-1 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 short:py-0.5 text-sm text-amber-950' : ''
}
