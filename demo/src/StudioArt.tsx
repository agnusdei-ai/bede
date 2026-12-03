import { useTranslation } from 'react-i18next'

/**
 * The studios' art, drawn in pencil, with a classical frame.
 *
 * Orator's Studio: a pencil drawing of William Shakespeare's head, made for
 * Bede from a photograph of the Chandos portrait (oil, c. 1600-10, National
 * Portrait Gallery, London; public domain), with Hamlet's own advice to the
 * players beneath it, quoted word for word. Essay Studio: a child at a writing
 * desk, drawing with a pencil, under a laurel sprig, drawn by hand for Bede as
 * an SVG, with the classical motto "Nulla dies sine linea". Both files are in
 * each app's public folder; nothing is fetched from anywhere else. Where the
 * art came from is in docs/VISUAL_IDENTITY.md.
 *
 * The demo's copy (demo/src/StudioArt.tsx) is this file byte for byte
 * (demo/src/oratorsParity.test.ts): import.meta.env.BASE_URL is "/" in the
 * app and "/bede/" in the demo.
 */
const FRAME = 'rounded-[50%] border border-gold-300 bg-parchment-50 p-1 ring-1 ring-sage-300 ring-offset-2 ring-offset-parchment-50'

export function ShakespeareArt() {
  const { t } = useTranslation()
  return (
    // On a phone the portrait sits small beside its caption, so the choices
    // stay near the top; from sm up it stands above it.
    <figure className="flex w-full shrink-0 flex-row items-center gap-3 sm:w-auto sm:flex-col sm:gap-0 sm:text-center" data-testid="orator-art">
      <img
        src={`${import.meta.env.BASE_URL}shakespeare-pencil.webp`} alt={t('oratorsStudio.artAlt')}
        width={360} height={451} className={`h-auto w-16 sm:w-28 ${FRAME}`}
      />
      <figcaption className="max-w-[16rem] font-serif text-xs leading-snug text-gray-700 sm:mt-2 sm:max-w-[11rem]">
        <span className="block font-semibold tracking-wide text-navy-800 [font-variant:small-caps]">{t('oratorsStudio.artName')}</span>
        <span className="block text-[0.7rem] tracking-wide text-gray-600">{t('oratorsStudio.artDates')}</span>
        <span className="mt-1 block italic">{t('oratorsStudio.artQuote')}</span>
        <span className="block text-[0.7rem] text-gray-500">{t('oratorsStudio.artQuoteSource')}</span>
      </figcaption>
    </figure>
  )
}

export function EssayArt() {
  const { t } = useTranslation()
  return (
    <figure className="mx-auto flex max-w-xs flex-col items-center text-center" data-testid="essay-art">
      <img
        src={`${import.meta.env.BASE_URL}essay-studio-art.svg`} alt={t('essayStudio.artAlt')}
        width={320} height={252} className="h-auto w-48 sm:w-56"
      />
      <figcaption className="font-serif text-xs leading-snug text-gray-700">
        <span className="block border-t border-gold-300 pt-1 font-semibold italic tracking-wide text-navy-800">{t('essayStudio.artMotto')}</span>
        <span className="block">{t('essayStudio.artMottoMeaning')}</span>
      </figcaption>
    </figure>
  )
}
