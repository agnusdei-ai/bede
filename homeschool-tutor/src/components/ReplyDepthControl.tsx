import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { Brain, Sparkles, Zap } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

import { MORE_ITEM_ATTR } from './MoreMenu'
import { useSessionStore } from '../store/sessionStore'
import type { ReplyDepth } from '../store/sessionStore'

export const REPLY_DEPTHS: readonly ReplyDepth[] = ['quicker', 'auto', 'deeper']

const ICONS: Record<ReplyDepth, LucideIcon> = {
  quicker: Zap,
  auto: Sparkles,
  deeper: Brain,
}

/**
 * How long Bede thinks before answering, as the learner chooses for this
 * sitting: Answer faster, Let Bede choose (the default) or Think longer. A row
 * in the lesson's More menu, built like VoiceSpeedControl: three tap buttons,
 * a picture and a word each, the chosen one pressed.
 *
 * The server caps every choice at medium and reads it only when the parent
 * allows it (SessionConfig.student_reply_choice); the caller renders this only
 * then. It changes nothing on a cloud provider, which the hint says. Kept in
 * the session store for this sitting only, never persisted.
 */
export default function ReplyDepthControl() {
  const { t } = useTranslation()
  const depth = useSessionStore((s) => s.replyDepth)
  const setDepth = useSessionStore((s) => s.setReplyDepth)
  const labelId = useId()
  const hintId = useId()

  return (
    <div className="px-3 py-1" data-testid="reply-depth-control">
      <p id={labelId} className="pb-1 text-sm text-navy-800">{t('replyDepth.label')}</p>
      <div role="group" aria-labelledby={labelId} aria-describedby={hintId} className="flex flex-wrap gap-1.5">
        {REPLY_DEPTHS.map((option) => {
          const Icon = ICONS[option]
          const chosen = option === depth
          return (
            <button
              key={option}
              type="button"
              {...{ [MORE_ITEM_ATTR]: '' }}
              aria-pressed={chosen}
              title={t(`replyDepth.${option}Hint`)}
              onClick={() => setDepth(option)}
              className={`flex min-h-[44px] min-w-[44px] flex-1 basis-[6rem] flex-col items-center justify-center gap-0.5 rounded-lg border px-1 py-1.5 text-sm font-medium break-words focus-visible:outline focus-visible:outline-2 focus-visible:outline-navy-400 ${
                chosen
                  ? 'border-navy-600 bg-navy-600 text-white'
                  : 'border-sage-300 bg-white text-navy-700 hover:bg-sage-50'
              }`}
            >
              <Icon aria-hidden="true" className="h-[1.25rem] w-[1.25rem]" />
              <span>{t(`replyDepth.${option}`)}</span>
            </button>
          )
        })}
      </div>
      <p id={hintId} className="pt-1 text-xs text-gray-500">{t('replyDepth.hint')}</p>
    </div>
  )
}
