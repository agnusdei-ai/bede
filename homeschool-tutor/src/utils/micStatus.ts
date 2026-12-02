/**
 * What the mic is doing, shown in words beside the chat box.
 *
 * The mic can take a few seconds to open on a phone, and a child who talks
 * before it listens is not heard. The chat used to say so only in a tooltip
 * (which a phone never shows) and in the text box's pale placeholder, so on a
 * phone the child saw nothing. Now a line above the chat row says "Wait… the
 * mic is getting ready" until the mic really listens, then "Talk now", in
 * text that meets 4.5:1 on the bar, and a screen reader hears the change.
 *
 * The mic button matches: while it gets ready it is solid navy with a
 * spinner (an active state, not one that looks switched off), and once it
 * listens it is the boldest state, the bright gradient with a pulsing ring.
 * Neither colour is the paused notice's.
 */
export type MicStatus = 'idle' | 'getting-ready' | 'live'

export function micStatusFor(isListening: boolean, isMicLive: boolean): MicStatus {
  if (!isListening) return 'idle'
  return isMicLive ? 'live' : 'getting-ready'
}

/** The mic button while it gets ready: solid, active, not the live gradient. */
export const MIC_GETTING_READY = 'bg-navy-600 text-white ring-2 ring-navy-300'

/** The status line: empty and without height when the mic is idle. */
export function micStatusClass(status: MicStatus): string {
  if (status === 'idle') return 'text-sm'
  if (status === 'live') return 'mb-1.5 text-sm font-bold text-sage-900'
  return 'mb-1.5 text-sm font-semibold text-navy-800'
}
