/**
 * The lesson while the "move on" row is showing. The row takes its height from
 * the conversation, so on a small screen everything beside the conversation has
 * to give way: the row becomes one line of short buttons, and the extra cards
 * (the practice card, the recitation and Orator row) are hidden, not removed,
 * so a half-typed answer is still there afterwards.
 *
 * "Small" is the box holding the chat AND the row (LESSON_BOX): narrower than
 * 30 rem (a phone upright, or large text) or shorter than 44 rem (a phone on
 * its side, a short laptop window, or large text). Both are in rem, so they follow the
 * text size. The box is measured rather than the chat, whose height the row
 * itself changes. jsdom lays nothing out: sizes are checked in a real browser.
 */

/** A size container, named so only these rules answer to it. */
export const LESSON_BOX = '[container-type:size] [container-name:lesson]'

export const MOVE_ON_BAR = 'shrink-0 border-t border-sage-200 bg-white px-[8px] py-[6px] shadow-lg'
export const MOVE_ON_WORDS = 'w-full [@container_lesson_(max-width:30rem)_or_(max-height:44rem)]:sr-only'
export const MOVE_ON_BUTTON = 'inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-2 rounded-xl px-[10px] text-sm font-medium'
export const MOVE_ON_LONG = '[@container_lesson_(max-width:30rem)_or_(max-height:44rem)]:hidden'
export const MOVE_ON_SHORT = 'hidden [@container_lesson_(max-width:30rem)_or_(max-height:44rem)]:inline'
/** The list button: no words in a small box, and gone at very large text. */
export const MOVE_ON_LIST = '[@container_lesson_(max-width:16rem)]:hidden'
export const MOVE_ON_LIST_WORDS = '[@container_lesson_(max-width:30rem)_or_(max-height:44rem)]:hidden'

/** Around an extra card in the chat. */
export const CARD_ASIDE = 'contents [@container_lesson_(max-width:30rem)_or_(max-height:44rem)]:hidden'
/** The recitation and Orator row. */
export const CARD_ROW_ASIDE = '[@container_lesson_(max-width:30rem)_or_(max-height:44rem)]:hidden'
/** A thinner chat bar at very large text, or in a very short box (large text
 *  on a phone on its side). */
export const THIN_CHAT_BAR = '[&>[data-chat-bar]]:[@container_lesson_(max-width:16rem)_or_(max-height:20rem)]:!py-[4px]'
