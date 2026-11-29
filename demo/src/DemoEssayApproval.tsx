import { useEffect, useState } from 'react'

import EssayStudioApproval from './EssayStudioApproval'
import { listEssayDrafts } from './essayStudioApi'
import type { EssayParentDraftSummary } from './essayStudioApi'

/**
 * Bede's readings of the visitor's finished essays, to accept, edit or
 * reject, in the demo's own Parent Setup (owner direction 2026-11-29). The
 * same screen a family uses (EssayStudioApproval, mirrored), marked `demo`
 * so it says nothing is kept. Everything lives in memory for the demo
 * session and applies to no record. Renders nothing until there is a draft.
 */
export default function DemoEssayApproval({ token }: { token: string }) {
  const [drafts, setDrafts] = useState<EssayParentDraftSummary[] | null>(null)

  useEffect(() => {
    let live = true
    listEssayDrafts(token, '')
      .then((r) => { if (live) setDrafts(r.drafts) })
      .catch(() => { if (live) setDrafts(null) })
    return () => { live = false }
  }, [token])

  if (!drafts || drafts.length === 0) return null
  return <EssayStudioApproval token={token} studentName="" drafts={drafts} demo />
}
