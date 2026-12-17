import { useRef, useState } from 'react'

export type UpperLesson = {
  id: string
  title: string
  subject: string
  objectives?: string[]
  entry_evidence?: string
  steps?: Array<{ mode: string; instruction: string; minutes: number; materials?: string[] }>
  assessments?: Array<{ kind: string; prompt: string }>
  safety?: { hazards: string[]; supervision: string; stop_escalation: string; safer_alternative: string }
  access?: { construct: string; supports: string[]; alternative_response: string }
  sources?: Array<{ title: string; url: string; edition: string; locator: string; attribution: string; notices: string[] }>
}

function textRecord(value: unknown, scalar: string[], lists: string[]) {
  if (!value || typeof value !== 'object') return false
  const row = value as Record<string, unknown>
  return scalar.every(key => typeof row[key] === 'string')
    && lists.every(key => Array.isArray(row[key]) && (row[key] as unknown[]).every(x => typeof x === 'string'))
}

export function validUpperLesson(value: unknown): value is UpperLesson {
  if (!value || typeof value !== 'object') return false
  const row = value as Record<string, unknown>
  return ['id', 'title', 'subject'].every(key => typeof row[key] === 'string' && !!row[key])
    && (row.objectives === undefined || (Array.isArray(row.objectives) && row.objectives.every(x => typeof x === 'string')))
    && (row.entry_evidence === undefined || typeof row.entry_evidence === 'string')
    && (row.steps === undefined || (Array.isArray(row.steps) && row.steps.every(x =>
      !!x && typeof x === 'object' && typeof x.mode === 'string' && typeof x.instruction === 'string'
      && typeof x.minutes === 'number' && Number.isFinite(x.minutes) && x.minutes >= 0
      && (x.materials === undefined || (Array.isArray(x.materials) && x.materials.every((m: unknown) => typeof m === 'string'))))))
    && (row.assessments === undefined || (Array.isArray(row.assessments) && row.assessments.every(x =>
      !!x && typeof x === 'object' && typeof x.kind === 'string' && typeof x.prompt === 'string')))
    && (row.safety === undefined || textRecord(row.safety, ['supervision', 'stop_escalation', 'safer_alternative'], ['hazards']))
    && (row.access === undefined || textRecord(row.access, ['construct', 'alternative_response'], ['supports']))
    && (row.sources === undefined || (Array.isArray(row.sources) && row.sources.every(x =>
      textRecord(x, ['title', 'url', 'edition', 'locator', 'attribution'], ['notices']))))
}

export default function UpperLessonPreview({ lesson, es }: { lesson: UpperLesson; es: boolean }) {
  const content = useRef<HTMLDivElement>(null)
  const [printError, setPrintError] = useState(false)
  if (!lesson.steps?.length) return null
  const print = () => {
    setPrintError(false)
    const target = window.open('', '_blank')
    if (!target || !content.current) { setPrintError(true); return }
    try {
      target.opener = null
      const doc = target.document
      doc.title = lesson.title
      const style = doc.createElement('style')
      style.textContent = '@page{margin:16mm}body{font:12pt/1.5 Georgia,serif;color:#000;background:#fff;max-width:800px;margin:auto}h1{font-size:20pt}h4{margin-bottom:.25em;break-after:avoid}p,li,dd{white-space:pre-line}li,section{margin-bottom:1em}a:after{content:" (" attr(href) ")";font-size:10pt;overflow-wrap:anywhere}'
      doc.head.appendChild(style)
      const heading = doc.createElement('h1')
      heading.textContent = lesson.title
      doc.body.replaceChildren(heading, content.current.cloneNode(true))
      target.focus()
      target.print()
    } catch {
      target.close()
      setPrintError(true)
    }
  }
  const labels: Record<string, string> = es ? {
    guided: 'Práctica guiada', independent: 'Comprobación independiente',
    delayed: 'Retención posterior', transfer: 'Aplicación en otro contexto',
  } : { guided: 'Guided practice', independent: 'Independent check', delayed: 'Delayed check', transfer: 'Transfer' }
  return <details key={lesson.id} className="rounded-lg border bg-white p-3">
    <summary className="cursor-pointer font-semibold">{es ? 'Ver la lección original (inglés)' : 'Preview the lesson'}: {lesson.title}</summary>
    <button type="button" className="my-3 rounded-lg border px-3 py-2" onClick={print}>
      {es ? 'Imprimir lección' : 'Print lesson'}
    </button>
    {printError && <p role="alert">{es ? 'No se pudo abrir la impresión. Permite la ventana emergente y vuelve a intentarlo.' : 'Could not open printing. Allow the popup and try again.'}</p>}
    <div ref={content} className="mt-3 space-y-4">
      {!!lesson.objectives?.length && <section>
        <h4 className="font-semibold">{es ? 'Objetivos' : 'Objectives'}</h4>
        <ul className="list-disc space-y-1 pl-5">{lesson.objectives.map((text, n) => <li key={n}>{text}</li>)}</ul>
      </section>}
      {lesson.entry_evidence && <section><h4 className="font-semibold">{es ? 'Punto de partida' : 'Entry evidence'}</h4>
        <p className="whitespace-pre-line">{lesson.entry_evidence}</p></section>}
      {lesson.safety && <section><h4 className="font-semibold">{es ? 'Seguridad y supervisión' : 'Safety and supervision'}</h4>
        <p>{lesson.safety.supervision}</p>
        <ul className="list-disc pl-5">{lesson.safety.hazards.map((text, n) => <li key={n}>{text}</li>)}</ul>
        <p>{lesson.safety.stop_escalation}</p><p>{lesson.safety.safer_alternative}</p></section>}
      {lesson.access && <section><h4 className="font-semibold">{es ? 'Opciones de acceso' : 'Access options'}</h4>
        <p>{lesson.access.construct}</p>
        <ul className="list-disc pl-5">{lesson.access.supports.map((text, n) => <li key={n}>{text}</li>)}</ul>
        <p>{lesson.access.alternative_response}</p></section>}
      <ol className="list-decimal space-y-4 pl-5">
        {lesson.steps.filter(step => step.mode !== 'worked_example').map((step, n) =>
          <li key={n}><p className="whitespace-pre-line">{step.instruction}</p>
            {!!step.materials?.length && <p>{es ? 'Materiales' : 'Materials'}: {step.materials.join(', ')}</p>}
            <p className="mt-1 text-xs text-gray-600">{step.minutes} min</p></li>)}
      </ol>
      {!!lesson.assessments?.length && <section>
        <h4 className="font-semibold">{es ? 'Práctica y comprobaciones' : 'Practice and checks'}</h4>
        <dl className="space-y-3">{lesson.assessments.map((item, n) =>
          <div key={n}><dt className="font-medium">{labels[item.kind] ?? item.kind}</dt>
            <dd className="whitespace-pre-line">{item.prompt}</dd></div>)}</dl>
      </section>}
      {!!lesson.sources?.length && <section><h4 className="font-semibold">{es ? 'Fuentes y atribución' : 'Sources and attribution'}</h4>
        {lesson.sources.map((source, n) => <div key={n} className="mb-3">
          <p>{/^https?:\/\//.test(source.url)
            ? <a className="underline" href={source.url} target="_blank" rel="noopener noreferrer">{source.title}</a>
            : source.title} — {source.edition}; {source.locator}</p>
          <p>{source.attribution}</p>{source.notices.map((text, i) => <p key={i}>{text}</p>)}
        </div>)}</section>}
    </div>
  </details>
}
