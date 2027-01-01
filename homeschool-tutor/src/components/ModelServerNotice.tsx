import { useTranslation } from 'react-i18next'
import { ShieldAlert } from 'lucide-react'
import type { ModelServerStatus } from '../services/api'

/**
 * Parent Setup only. Shown when the Ollama on Bede's computer is older than
 * the version with the security fixes Bede expects (GET /admin/status's
 * `model_server`, homeschool-api/services/ollama_version.py), with the one
 * step that fixes it. Lessons are not affected, a child never sees it, and it
 * shows nothing when the version is current, unknown or not Ollama's.
 */
export default function ModelServerNotice({ status }: { status?: ModelServerStatus | null }) {
  const { t } = useTranslation()
  if (!status?.update_needed) return null
  return (
    <section
      data-testid="model-server-notice"
      className="rounded-2xl border border-parchment-200 bg-white px-4 py-3 text-sm text-navy-700"
    >
      <h2 className="flex items-center gap-2 font-semibold text-navy-800">
        <ShieldAlert className="h-4 w-4" aria-hidden="true" />
        {t('modelServer.title')}
      </h2>
      <p className="mt-1">{t('modelServer.what', { installed: status.installed, minimum: status.minimum })}</p>
      <p className="mt-1 text-navy-600">{t('modelServer.next')}</p>
    </section>
  )
}
