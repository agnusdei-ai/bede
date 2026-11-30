/**
 * Mirror of the four classes homeschool-tutor/src/utils/lessonHeaderLayout.ts
 * gives Essay Studio's top-bar button (EssayStudioEntry.tsx, which is the
 * app's file with only its imports changed; essayParity.test.ts). The demo
 * does not import the app at runtime, so these are copies, and
 * lessonHeaderLayout.test.ts fails if any differs from the app's.
 *
 * They are container queries on the top bar's own width in rem, so the text
 * size counts: the demo's header (App.tsx) is the size container they are
 * measured against, as the app's lesson header is. Below 12rem (a phone at
 * 200% text) the button shows its icon alone, below 42rem the short word,
 * and from 42rem the full name.
 */

/** An icon-only bar button's padding in NARROW: the 44px floor, not rem. */
export const NARROW_BUTTON_PADDING_CLASS = '[@container(max-width:11.99rem)]:px-1.5'

/** Essay Studio's labels: none in NARROW, a short word when STACKED, the
 * full name from WIDE. */
export const ESSAY_SHORT_LABEL_CLASS =
  'hidden [@container(min-width:12rem)]:inline [@container(min-width:42rem)]:hidden'
export const ESSAY_FULL_LABEL_CLASS = 'hidden [@container(min-width:42rem)]:inline'

/** A popover opened from the bar: fixed just below its button, right-aligned
 * and clamped to the screen at any text size. */
export const BAR_PANEL_CLASS =
  'fixed inset-x-2 z-40 ml-auto w-[min(24rem,calc(100vw_-_1rem))]'
