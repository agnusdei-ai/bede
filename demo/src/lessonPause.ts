/**
 * The lesson's paused state: what Bede and the server agree on.
 *
 * A child can ask Bede to pause (the Pause button, or by saying or typing
 * "wait", "give me a minute", "espérame tantito"…). While paused, nothing is
 * Bede-initiated: no idle [CONTINUE] turn, no Voice-on mic auto-start, no mic
 * prewarm. The pause ends only on the child's own action: tapping
 * "Keep going" (which sends RESUME_SENTINEL), sending a message, or pressing
 * the mic. The mandatory hourly break, the session cap and the idle logouts
 * are untouched: a pause is time on the clock like any other.
 *
 * The server recognizes a spoken or typed request (homeschool-api's
 * services/pause_request.py) and answers with one line and a
 * `{"type": "pause"}` chunk. Mirrored in homeschool-tutor/src/utils/lessonPause.ts;
 * this file's lessonPause.test.ts asserts the two agree and
 * homeschool-api/tests/test_pause_request.py that both match the server.
 */

/** Sent when the child taps "Keep going". Its own rule in Bede's prompt. */
export const RESUME_SENTINEL = '[RESUME]'

/** The stream chunk type the server sends after its acknowledgment. */
export const PAUSE_CHUNK_TYPE = 'pause'
