import { useState } from 'react'
import { ArrowUp, Loader2 } from 'lucide-react'
import {
  fetchReportSections,
  proposeReportSections,
  REPORT_SECTIONS,
  saveReportSections,
  type ReportSection,
} from '../services/api'

const NAMES: Record<ReportSection, string> = {
  waiting: 'Waiting for you',
  done: 'What got done',
  standout: 'One to show you',
  held: 'Held this week',
  not_reached: 'Not reached',
  coming_up: 'Coming up',
}

/** Changing the weekly report from Ask Bede: the parent says what they want or
 * ticks it, sees the result, and saves. Nothing changes until they save. */
export default function ReportLayout({ token, sandboxPin }: { token: string; sandboxPin: string }) {
  const [open, setOpen] = useState(false)
  const [sections, setSections] = useState<ReportSection[] | null>(null)
  const [request, setRequest] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  const run = async (work: () => Promise<void>) => {
    setBusy(true)
    setMessage('')
    try {
      await work()
    } catch (e) {
      setMessage(e instanceof Error ? e.message : 'Something went wrong. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  const toggleOpen = () => {
    setOpen(!open)
    if (!open && !sections) void run(async () => setSections(await fetchReportSections(token)))
  }

  const suggest = () => {
    if (!sandboxPin.trim()) return setMessage('Enter the sandbox PIN above first.')
    void run(async () => {
      setSections(await proposeReportSections(token, { sandbox_pin: sandboxPin, request: request.trim() }))
      setMessage('This is what Bede suggests. Press Save to keep it.')
    })
  }

  const shown = sections ?? []
  const rows = [...shown, ...REPORT_SECTIONS.filter((s) => !shown.includes(s))]

  return (
    <div className="max-w-2xl mx-auto mb-2 text-xs text-gray-600">
      <button type="button" onClick={toggleOpen} aria-expanded={open} className="min-h-[44px] text-navy-600 font-medium underline">
        Change my weekly report
      </button>
      {open && (
        <div className="max-h-[50vh] overflow-y-auto space-y-2 pb-2">
          <div className="flex gap-2">
            <input
              aria-label="What to change in the weekly report"
              value={request}
              onChange={(e) => setRequest(e.target.value)}
              placeholder="e.g. Put finished work first and leave out Coming up"
              maxLength={600}
              className="flex-1 min-h-[44px] px-3 text-sm border border-gray-200 rounded-lg"
            />
            <button type="button" onClick={suggest} disabled={busy || !request.trim()} className="min-h-[44px] px-3 rounded-lg bg-navy-500 text-white disabled:opacity-40">
              {busy ? <Loader2 size={14} className="animate-spin" /> : 'Suggest'}
            </button>
          </div>
          {sections && (
            <>
              <ul>
                {rows.map((id) => {
                  const at = shown.indexOf(id)
                  return (
                    <li key={id} className="flex items-center gap-2">
                      <label className="min-h-[44px] flex-1 flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={at >= 0}
                          onChange={() => setSections(at >= 0 ? shown.filter((s) => s !== id) : [...shown, id])}
                        />
                        {NAMES[id]}
                      </label>
                      {at > 0 && (
                        <button
                          type="button"
                          aria-label={`Move ${NAMES[id]} up`}
                          className="min-h-[44px] min-w-[44px] flex items-center justify-center"
                          onClick={() => {
                            const next = [...shown]
                            ;[next[at - 1], next[at]] = [next[at], next[at - 1]]
                            setSections(next)
                          }}
                        >
                          <ArrowUp size={14} />
                        </button>
                      )}
                    </li>
                  )
                })}
              </ul>
              <button
                type="button"
                disabled={busy || !shown.length}
                onClick={() => void run(async () => {
                  setSections(await saveReportSections(token, shown))
                  setMessage('Saved. Your report on the Progress page now looks like this.')
                })}
                className="min-h-[44px] px-4 rounded-lg bg-sage-600 text-white disabled:opacity-40"
              >
                Save
              </button>
            </>
          )}
          {message && <p role="status">{message}</p>}
        </div>
      )}
    </div>
  )
}
