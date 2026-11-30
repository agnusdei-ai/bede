import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { PersonStanding, Rabbit, Turtle } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

import { MORE_ITEM_ATTR } from './MoreMenu'
import { useVoiceSpeed, VOICE_SPEEDS } from '../hooks/useVoiceSpeed'
import type { VoiceSpeed } from '../hooks/useVoiceSpeed'

const ICONS: Record<VoiceSpeed, LucideIcon> = {
  slow: Turtle,
  normal: PersonStanding,
  faster: Rabbit,
}

/**
 * How fast Bede talks: Slow, Normal or Faster, one tap each. A row in the
 * lesson's More menu, beside the other things a child sets for themselves
 * (the background theme), so it stays out of the lesson bar.
 *
 * Three buttons side by side, each a picture and a word (a turtle, a person,
 * a rabbit), with the chosen one filled in and marked pressed. No slider and
 * no numbers: a child picks what they can see and read. Each button's name
 * is its own word; its title says what it does, which TouchTitles shows on a
 * tap. Each button is at least 6rem wide (rem, so it follows the text-size
 * control): side by side at ordinary text, one under another on a phone at
 * large text, where three across clipped "Normal" (measured in Chromium).
 *
 * The caller renders it only while Bede's voice can actually speak, so it
 * never offers a speed for a voice that is silent.
 */
export default function VoiceSpeedControl() {
  const { t } = useTranslation()
  const { speed, setSpeed } = useVoiceSpeed()
  const labelId = useId()

  return (
    <div className="px-3 py-1" data-testid="voice-speed-control">
      <p id={labelId} className="pb-1 text-sm text-navy-800">{t('voiceSpeed.label')}</p>
      <div role="group" aria-labelledby={labelId} className="flex flex-wrap gap-1.5">
        {VOICE_SPEEDS.map((option) => {
          const Icon = ICONS[option]
          const chosen = option === speed
          return (
            <button
              key={option}
              type="button"
              {...{ [MORE_ITEM_ATTR]: '' }}
              aria-pressed={chosen}
              title={t(`voiceSpeed.${option}Hint`)}
              onClick={() => setSpeed(option)}
              className={`flex min-h-[44px] min-w-[44px] flex-1 basis-[6rem] flex-col items-center justify-center gap-0.5 rounded-lg border px-1 py-1.5 text-sm font-medium break-words focus-visible:outline focus-visible:outline-2 focus-visible:outline-navy-400 ${
                chosen
                  ? 'border-navy-600 bg-navy-600 text-white'
                  : 'border-sage-300 bg-white text-navy-700 hover:bg-sage-50'
              }`}
            >
              <Icon aria-hidden="true" className="h-[1.25rem] w-[1.25rem]" />
              <span>{t(`voiceSpeed.${option}`)}</span>
            </button>
          )
        })}
      </div>
    </div>
  )
}
