/**
 * The chat box row's layout (SocraticChat.tsx), in one place.
 *
 * WHAT WENT WRONG. The row was one line that never wrapped: the writing pad,
 * photo, upload, Bede's picture, the sound button, the voice-mode button and
 * the mic, then the text box, then Send. On a 375 px phone at normal text that
 * left the text box 26 px wide and pushed Send off the right edge; at 150% and
 * 200% text the mic went off the screen too. The demo had already fixed the
 * same row by letting it wrap.
 *
 * THE RULE NOW. The row wraps. The text box and Send are one group that is
 * never narrower than TEXT_GROUP_MIN (a comfortable box plus Send), or the
 * whole row when the row is narrower than that. When the buttons and that
 * group do not fit on one line, the group drops to a line of its own and
 * takes the full width, and the buttons stay above it, wrapping again only
 * if they need to. The mic is the last button, so it is always on screen and
 * always just above (or beside) the text box. Nothing is hidden and no new
 * menu or setting was added.
 *
 * Every button is exactly 44 px square, and the gaps between them are in px,
 * not rem, so a target never shrinks below 44 px and the buttons do not
 * balloon at 200% text and eat the room the text box and the conversation
 * need: at 200% on a 375 px phone the five buttons and the mic still share
 * one line.
 *
 * Bede's small picture is decoration (the sound button already shows when he
 * is speaking), so it leaves the row when the row is narrower than
 * 40 rem: that is what lets the five buttons and the mic share one
 * line on a phone at normal text. The bar is a size container, so this
 * follows the text size, the same technique lessonHeaderLayout.ts and
 * MathPieces.tsx use.
 *
 * On a short screen (a landscape phone) the group may be narrower, so the box
 * can stay beside the buttons and the conversation keeps its height.
 */

/** The bar around the row: a size container for the avatar rule below. */
export const CHAT_BAR = 'px-4 py-3 short:py-2 bg-parchment-50 border-t border-sage-200 [container-type:inline-size]'

/** The row itself. */
export const CHAT_ROW = 'flex flex-wrap gap-[8px] short:gap-[4px] items-end'

/** Every button in the row: at least 44 px square, icon centred. */
export const CHAT_TARGET = 'h-[44px] w-[44px] shrink-0 inline-flex items-center justify-center'

/** The text box and Send, kept together. */
export const TEXT_GROUP = 'flex flex-1 items-end gap-[8px] short:gap-[4px] min-w-[min(100%,15rem)] short:min-w-[min(100%,10rem)]'

/**
 * The hint under the row ("hold the mic to talk"). It repeats what the mic's
 * own label says, so it leaves when the row is narrower than 16 rem (a phone
 * at 150% text or more), where each line of it costs the conversation room.
 */
export const CHAT_HINT_HIDE = '[@container(max-width:16rem)]:hidden'

/** The text box inside that group. */
export const TEXT_BOX_WIDTH = 'min-w-0 flex-1'

/** Bede's picture leaves the row below a 40 rem content width. */
export const CHAT_AVATAR_HIDE = '[@container(max-width:40rem)]:hidden'
