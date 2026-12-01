/**
 * The lesson top bar's layout (TutorSession.tsx), in one place.
 *
 * Modelled on the demo's top bar (#941): the subject, the clocks, Essay
 * Studio, Orator's Studio and a labelled More menu stay in the bar, and
 * everything else (the background theme, Meet Bede again, feedback, ending
 * the session, logging out, the debug panel) is a row in More.
 *
 * WHY CONTAINER QUERIES, NOT VIEWPORT BREAKPOINTS. The reader can scale the
 * text to 200% (TextSizeControl scales the ROOT font size), and every size in
 * the bar is in rem, so what decides whether a row fits is the bar's width
 * IN REM, not in pixels. A 375 px phone at 200% text has about 7 rem of room;
 * the same phone at 100% about 19. Viewport breakpoints cannot tell those
 * apart, which is how the one-row bar ran off the screen (the Essay Studio
 * button started at x=372 on a 375 px phone at 200%, and Log out at x=616 at
 * 100%). The header is a size container and each threshold below is its
 * CONTENT width in rem, which follows the text size exactly. MathPieces.tsx
 * uses the same technique for the ten-frame.
 *
 * The three layouts, by content width:
 *   - WIDE and up: one row. Bede, the name, the subject; the clocks, Essay
 *     Studio, Orator's Studio and More on the right.
 *   - STACKED (NARROW up to WIDE): Bede, the name and the three buttons on the
 *     first row; the subject and the clocks on a second, full-width row.
 *   - NARROW (below 12 rem: a phone at 200% text): two rows, both short,
 *     because both sit beside the text-size button and the conversation
 *     needs the height (the browser journeys require it to keep a quarter of
 *     the screen at 200%). The subject (its small label kept for screen
 *     readers) and More on the first; the clocks and Essay Studio on the
 *     second. Bede's picture and the name leave the bar (the name heads the
 *     More menu) and Orator's Studio becomes a row in More. The two groups
 *     below become `display: contents` here so their buttons can be ordered
 *     into those rows; they are plain divs with no role, so nothing leaves
 *     the accessibility tree.
 *
 * Right padding: TextSizeControl floats at top-3 right-3 and is w-11 with a
 * 44px floor, so the bar keeps clear of 0.75rem + max(2.75rem, 44px), plus a
 * quarter rem of air. That is pr-14 in the demo; here it is written so it
 * also holds below 100% text, where the 44px floor is wider than 2.75rem.
 *
 * Top padding is on the row, half a rem (a quarter when WIDE, so a phone on
 * its side keeps its old 60 px bar; an eighth in NARROW), and the header
 * adds the safe-area inset. The old bar used `pt-safe py-2`, and pt-safe's
 * padding-top overrides py-2's, so on a screen with no notch it had no top
 * padding at all; it was one centred row and nothing showed it.
 */

/** Below this content width (rem), the NARROW layout. */
export const NARROW_REM = 12
/** From this content width (rem), the learner's name shows in the bar. */
export const NAME_REM = 16
/** From this content width (rem), the bar is one row. 36, not higher: an
 * iPhone 15 on its side (734 x 343) has a 41-rem bar at 100% text, and the
 * two-row layout there left the conversation 32 px tall (the mobile browser
 * journey's session start timed out in WebKit on exactly that screen).
 * Measured to fit one row at 36 rem with the clock, all three buttons and a
 * truncated name and subject. */
export const WIDE_REM = 36
/** From this content width (rem), Orator's Studio shows its name. */
export const ORATOR_WORD_REM = 58

// Tailwind only generates classes it can see written out in full, so every
// class below is a literal; lessonHeaderLayout.test.ts checks each threshold
// in them against the numbers above. NARROW is written as max-width 11.99rem
// so it never overlaps the min-width 12rem classes.

export const HEADER_CLASS =
  'bg-parchment-50 border-b border-sage-200 shrink-0 pl-4 pr-[max(3.75rem,calc(1rem_+_44px))] pt-safe [container-type:inline-size]'

export const HEADER_ROW_CLASS =
  'flex flex-wrap items-center gap-2 py-2 [@container(min-width:36rem)]:flex-nowrap [@container(min-width:36rem)]:py-1 '
  + '[@container(max-width:11.99rem)]:gap-1 [@container(max-width:11.99rem)]:py-0.5 short:flex-nowrap short:gap-1.5 short:py-1'

/** Bede's picture and the learner's name. A zero flex-basis, so a long name
 * never wraps the buttons beside it onto a row of their own; it truncates.
 * From WIDE it shrinks eight times as fast as the subject, so on a tight
 * single row the name gives way before the subject name does. */
export const BRAND_CLASS =
  'hidden min-w-0 flex-[1_1_0%] items-center gap-2 [@container(min-width:12rem)]:flex '
  + '[@container(min-width:36rem)]:flex-[0_8_auto] short:!hidden'

export const NAME_CLASS =
  'hidden min-w-0 max-w-[8rem] truncate text-sm font-semibold text-navy-700 [@container(min-width:16rem)]:block'

/** The subject and the clocks: their own row when STACKED, inline when WIDE,
 * dissolved into the two rows when NARROW. */
export const LESSON_CLASS =
  'order-last flex min-w-0 basis-full flex-wrap items-center gap-2 '
  + '[@container(min-width:36rem)]:order-none [@container(min-width:36rem)]:basis-auto '
  + '[@container(min-width:36rem)]:flex-1 [@container(min-width:36rem)]:flex-nowrap '
  + '[@container(max-width:11.99rem)]:contents short:order-none short:basis-auto short:flex-1 short:flex-nowrap short:gap-1'

/** The subject button grows to fill its row and never squeezes below 9rem
 * there; the clocks wrap under it instead. From WIDE it may shrink. NARROW:
 * first, beside More, and wide enough that the clocks always wrap. */
export const SUBJECT_BUTTON_CLASS =
  'flex min-w-0 flex-[1_1_9rem] flex-col items-start [@container(min-width:36rem)]:flex-[0_1_auto] '
  + '[@container(max-width:11.99rem)]:order-1 [@container(max-width:11.99rem)]:flex-[1_1_0%] [@container(max-width:11.99rem)]:min-w-[3rem] min-h-[44px] short:flex-[1_1_4rem]'

/** The small "Learning Subject" label: kept for screen readers in NARROW. */
export const SUBJECT_LABEL_CLASS =
  'text-[10px] font-semibold text-sage-600 uppercase tracking-wide leading-none mb-1 [@container(max-width:11.99rem)]:sr-only short:sr-only'

export const SUBJECT_PILL_CLASS =
  'flex max-w-full min-w-0 items-center gap-1.5 px-3 py-1.5 rounded-full bg-sage-100 text-sage-800 text-sm font-medium border border-sage-300 hover:bg-sage-200 transition-colors '
  + '[@container(max-width:11.99rem)]:px-2 [@container(max-width:11.99rem)]:py-0.5 [@container(max-width:11.99rem)]:leading-none short:py-0.5 short:leading-none'

/** The subject's icon gives its room to the subject's name in NARROW. */
export const SUBJECT_ICON_CLASS = 'shrink-0 [@container(max-width:11.99rem)]:hidden'

export const STATUS_CLASS =
  'ml-auto flex shrink-0 items-center gap-2 short:gap-1 [@container(max-width:11.99rem)]:order-2 [@container(max-width:11.99rem)]:ml-0'

/** Essay Studio, Orator's Studio and More, on the right. */
export const ACTIONS_CLASS =
  'ml-auto flex shrink-0 items-center gap-2 short:gap-1 [@container(max-width:11.99rem)]:contents'

export const ESSAY_SLOT_CLASS =
  '[@container(max-width:11.99rem)]:order-4 [@container(max-width:11.99rem)]:ml-auto'

/** In NARROW, and on a SHORT screen (a landscape phone), Orator's Studio is a
 * row in More instead (ORATOR_MENU_SLOT). On a short screen the bar has no room
 * for its button beside the subject: measured in the real chat page at 568x320
 * and 200%, the subject button was 0 px wide with Orator's Studio in the bar.
 * The row in More keeps it reachable. */
export const ORATOR_SLOT_CLASS = '[@container(max-width:11.99rem)]:hidden short:!hidden'
export const ORATOR_MENU_SLOT_CLASS = '[@container(min-width:12rem)]:hidden short:!block'

export const MORE_SLOT_CLASS = '[@container(max-width:11.99rem)]:order-3'

/** An icon-only bar button's padding in NARROW: the 44px floor, not rem. */
export const NARROW_BUTTON_PADDING_CLASS = '[@container(max-width:11.99rem)]:px-1.5 [@container(max-width:11.99rem)]:py-1 [@container(max-width:11.99rem)]:leading-none'

/** Essay Studio's labels: none in NARROW, a short word when STACKED, the
 * full name from WIDE. */
export const ESSAY_SHORT_LABEL_CLASS =
  'hidden [@container(min-width:12rem)]:inline [@container(min-width:36rem)]:hidden short:!sr-only'
export const ESSAY_FULL_LABEL_CLASS = 'hidden [@container(min-width:36rem)]:inline'

export const ORATOR_LABEL_CLASS = 'hidden [@container(min-width:58rem)]:inline'

/** More's word, shown at every width (owner direction 2026-12-01: the
 * button must always say what it is, phone included). It is a span inside the
 * button, so it is the button's accessible name too. */
export const MORE_WORD_CLASS = 'whitespace-nowrap'

/** A popover opened from the bar (Essay Studio, Orator's Studio, More):
 * fixed just below its button, right-aligned and clamped to the screen at
 * any text size. Anchored to its button's edge with a rem width, a panel ran
 * off the left of an 820 px tablet at 200% text. */
export const BAR_PANEL_CLASS =
  'fixed inset-x-2 z-40 ml-auto w-[min(24rem,calc(100vw_-_1rem))]'

/** The More panel opens at the right edge, under the text-size button, so it
 * starts just below that button (the same clearance as the bar's right
 * padding, plus the safe-area inset) and may run to half a rem above the
 * bottom of the screen. Its own button is always on the first row, which
 * ends above that line. The panel used to stop 8rem short of the bottom,
 * which at 200% text on a phone on its side left it 87 px tall: tapping a
 * half-hidden row scrolled the panel and the theme picker, which closes on
 * any outside scroll, shut as it opened. */
export const MORE_PANEL_TOP_CLASS =
  'top-[calc(max(3.75rem,calc(1rem_+_44px))_+_env(safe-area-inset-top,0px))] '
  + 'max-h-[calc(100dvh_-_max(3.75rem,calc(1rem_+_44px))_-_env(safe-area-inset-top,0px)_-_0.5rem)]'
