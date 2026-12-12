import { ExternalLink } from 'lucide-react'
import { useTranslation } from 'react-i18next'

/** What the link needs from GET /tutor/composer-recording. */
export interface ListenRecording {
  url: string
  host: string
  licence: string
  performer?: string | null
  work_title: string
}

/**
 * A plain "Listen to a free recording" link for this week's composer work.
 *
 * It is only a link. It opens the free recording in a new tab, on the family's
 * own device; Bede plays nothing, embeds nothing and sends nothing, so no
 * connect or image rule is needed, and it starts no sound by itself. The host
 * sees the visit, like any link a family follows, and Bede does not. The
 * server only ever returns a recording a person opened and confirmed, and this
 * still refuses anything that is not https, so a bad value shows nothing.
 *
 * The demo carries this file byte for byte (demo/src/composerRecordingParity.test.ts).
 */
export default function ComposerRecordingLink({ recording }: { recording: ListenRecording | null }) {
  const { t } = useTranslation()
  if (!recording || !recording.url.startsWith('https://')) return null
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1" data-testid="composer-recording">
      <a
        href={recording.url}
        target="_blank"
        rel="noopener noreferrer"
        aria-label={t('composerRecording.label', { work: recording.work_title, host: recording.host })}
        className="inline-flex min-h-[44px] items-center gap-2 rounded-lg border border-navy-300 bg-white px-3 py-2 text-sm font-medium text-navy-700 hover:bg-navy-50"
      >
        <ExternalLink size={16} aria-hidden="true" /> {t('composerRecording.link')}
      </a>
      <span className="text-xs text-navy-600">
        {t('composerRecording.note', {
          host: recording.host,
          licence: recording.licence,
          by: recording.performer ? t('composerRecording.by', { performer: recording.performer }) : '',
        })}
      </span>
    </div>
  )
}
