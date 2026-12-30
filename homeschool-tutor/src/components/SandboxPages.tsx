import { useEffect, useState } from 'react'
import { Loader2, Paperclip, X } from 'lucide-react'
import { fetchSandboxPageRoute, readSandboxPages, type SandboxPageRoute } from '../services/api'
import { readFileAsBase64 } from '../utils/fileBase64'
import { PART_MAX_FILES, splitIntoParts, uploadProblem } from '../utils/uploadParts'

export interface AttachedPages {
  text: string
  count: number
  cloudConsent: boolean
}

interface Props {
  token: string
  sandboxPin: string
  attached: AttachedPages | null
  onAttach: (pages: AttachedPages) => void
  onRemove: () => void
}

/** Pages a parent adds to Ask Bede. They go through Practice Coach's upload
 * checks; nothing is stored. */
export default function SandboxPages({ token, sandboxPin, attached, onAttach, onRemove }: Props) {
  const [route, setRoute] = useState<SandboxPageRoute | null>(null)
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  useEffect(() => {
    let live = true
    fetchSandboxPageRoute(token)
      .then((r) => { if (live) setRoute(r) })
      .catch(() => { if (live) setMessage('Bede could not check where pages would be read.') })
    return () => { live = false }
  }, [token])

  const usesCloud = !!route && !route.local_available && !!route.cloud_provider
  const noReader = !!route && !route.local_available && !route.cloud_provider

  const pick = async (list: FileList | null) => {
    const files = Array.from(list ?? [])
    if (!files.length) return
    setMessage('')
    if (!sandboxPin.trim()) return setMessage('Enter the sandbox PIN above first.')
    if (usesCloud && !consent) return setMessage('Tick the box before adding pages.')
    if (files.length > PART_MAX_FILES || uploadProblem(files) || splitIntoParts(files).length > 1) {
      return setMessage(`Add up to ${PART_MAX_FILES} files, 24 MB in all.`)
    }
    setBusy(true)
    try {
      const pages = await Promise.all(files.map(async (file) => ({ data: await readFileAsBase64(file) })))
      const read = await readSandboxPages(token, { sandbox_pin: sandboxPin, pages, cloud_consent: usesCloud && consent })
      onAttach({ text: read.text, count: read.pages_read, cloudConsent: usesCloud && consent })
    } catch (e) {
      setMessage(e instanceof Error ? e.message : 'Bede could not read those pages. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  if (attached) {
    return (
      <div className="max-w-2xl mx-auto mb-2 flex flex-wrap items-center gap-2 text-xs text-gray-600">
        <span>{attached.count === 1 ? '1 page added' : `${attached.count} pages added`}. Bede is reading along.</span>
        <button type="button" onClick={onRemove} className="min-h-[44px] px-2 flex items-center gap-1 text-navy-600 underline">
          <X size={14} /> Remove pages and start over
        </button>
      </div>
    )
  }

  return (
    <div className="max-w-2xl mx-auto mb-2 space-y-1 text-xs text-gray-600">
      <div className="flex flex-wrap items-center gap-3">
        <label className="min-h-[44px] flex items-center gap-1.5 text-navy-600 font-medium cursor-pointer focus-within:ring-2 focus-within:ring-sage-300 rounded-lg">
          {busy ? <Loader2 size={14} className="animate-spin" /> : <Paperclip size={14} />}
          {busy ? 'Checking and reading your pages…' : 'Add pages'}
          <input
            type="file"
            multiple
            accept="image/jpeg,image/png,image/webp,image/avif,application/pdf"
            disabled={busy || noReader || !route}
            aria-label="Add pages"
            className="sr-only"
            onChange={(e) => { void pick(e.target.files); e.target.value = '' }}
          />
        </label>
        {usesCloud && (
          <label className="min-h-[44px] flex items-center gap-2">
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            Send my pages to {route?.cloud_provider}. It may keep them for up to 30 days.
          </label>
        )}
      </div>
      {noReader && <p>No AI model on this install can read pages.</p>}
      {message && <p role="alert" className="text-red-600">{message}</p>}
    </div>
  )
}
