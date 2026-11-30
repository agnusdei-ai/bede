import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Volume2, VolumeX } from 'lucide-react'
import { fetchVoiceStatus, type VoiceStatus } from '../services/api'

/**
 * Parent Setup only. Tells a parent whether Bede speaks aloud on this
 * computer, and if not, whether the voice isn't set up or is set up but not
 * answering right now, with the next step for each. A child never sees any
 * of this: in a lesson an unspoken line is simply shown, with no error. Every feature speaks only in Bede's own voice; with none set
 * up, or a voice set up but not responding, Bede continues without narration
 * and never uses another voice (docs/DECISIONS.md entry 46), and this is
 * where a parent learns why. An installed Bede is local-only for voice (owner
 * ruling 2026-11-30): it never speaks through a cloud voice, so "not set up"
 * points to the local voice or to staying text-first, never to an OpenAI key.
 * The cloud wording is reached only on the public demo. Shows nothing when the
 * status cannot be read.
 */
export default function VoiceStatusNotice({ token }: { token: string }) {
  const { t } = useTranslation()
  const [status, setStatus] = useState<VoiceStatus | null>(null)

  useEffect(() => {
    let live = true
    fetchVoiceStatus(token).then((s) => { if (live) setStatus(s) })
    return () => { live = false }
  }, [token])

  if (!status) return null
  const key = !status.configured ? (status.reason === 'off' ? 'off' : 'none')
    : status.available === false ? 'down'
      : status.where === 'local' ? 'local' : 'cloud'
  const Icon = key === 'local' || key === 'cloud' ? Volume2 : VolumeX
  return (
    <section
      data-testid="voice-status"
      data-voice={key}
      className="rounded-2xl border border-parchment-200 bg-white px-4 py-3 text-sm text-navy-700"
    >
      <h2 className="flex items-center gap-2 font-semibold text-navy-800">
        <Icon className="h-4 w-4" aria-hidden="true" />
        {t('voiceStatus.title')}
      </h2>
      <p className="mt-1">{t(`voiceStatus.${key}.what`)}</p>
      <p className="mt-1 text-navy-600">{t(`voiceStatus.${key}.next`)}</p>
    </section>
  )
}
