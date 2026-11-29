import type { ReactNode } from 'react'

/**
 * The login screen's "illuminated page" (owner choice 2026-11-29): a vellum
 * page with an ornate grapevine in each corner (owner: "more grape vines
 * and ornate work", soft colours), a ruled border, a grape fleuron and an
 * illuminated initial. Every ornament is drawn here
 * in SVG, so there is no outside artwork to license or fetch. Mirrored in
 * the demo (demo/src/IlluminatedPage.tsx), byte for byte apart from imports.
 */

/** A five-lobed vine leaf with its veins, centred on the origin. */
const LEAF = 'M0 -11 C3 -8 7 -9 8 -5 C12 -4 11 1 7 2 C10 5 7 10 2 8 L0 11 L-2 8 C-7 10 -10 5 -7 2 C-11 1 -12 -4 -8 -5 C-7 -9 -3 -8 0 -11 Z'

function Leaf({ transform }: { transform: string }) {
  return (
    <g transform={transform}>
      <path d={LEAF} className="fill-sage-400" opacity="0.9" />
      <path d="M0 10 V-8 M0 2 L6 -3 M0 2 L-6 -3 M0 6 L5 3 M0 6 L-5 3" className="stroke-sage-100" strokeWidth="0.7" fill="none" />
    </g>
  )
}

/** A hanging bunch of grapes: four, three, two, one, with a gilt glint. */
function Grapes({ transform }: { transform: string }) {
  const rows = [[0, 6, 12, 18], [3, 9, 15], [6, 12], [9]]
  return (
    <g transform={transform}>
      {rows.flatMap((xs, r) => xs.map((x) => (
        <g key={`${r}-${x}`}>
          <circle cx={x} cy={r * 5.4} r="3.3" className="fill-madder-300" opacity="0.78" />
          <circle cx={x - 1} cy={r * 5.4 - 1.1} r="0.9" className="fill-parchment-50" opacity="0.8" />
        </g>
      )))}
      <circle cx="9" cy="-4" r="1.3" className="fill-gold-400" />
    </g>
  )
}

/* Decoration is sized in px, never rem: a child's text-size setting (up to
 * 200%) scales rem, and ornaments that grew with the text took the room the
 * enlarged text needed. */

/** One corner's grapevine: a winding stem with tendrils, four leaves and a
 * hanging bunch, inside a faint ruled bracket. Drawn for the top-left
 * corner; the other three are the same drawing flipped. */
function Vine({ className }: { className: string }) {
  return (
    <svg viewBox="0 0 120 120" aria-hidden="true" focusable="false"
      className={`pointer-events-none absolute h-[96px] w-[96px] sm:h-[128px] sm:w-[128px] ${className}`}>
      <path d="M4 118 V22 Q4 4 22 4 H118" fill="none" className="stroke-sage-300" strokeWidth="1" />
      <g fill="none" strokeLinecap="round" className="stroke-sage-500">
        <path d="M9 118 C6 82 10 52 20 36 C31 19 52 9 80 9 C96 9 108 11 118 9" strokeWidth="2.4" />
        <path d="M20 36 C26 30 30 30 33 31" strokeWidth="1.4" />
        <path d="M33 31 c-6 -2 -6 -10 0 -11 c5 -1 7 5 3 7 c-3 1 -4 -2 -2 -3" strokeWidth="1.1" />
        <path d="M66 9 c2 -6 9 -6 9 0 c0 4 -5 4 -5 1" strokeWidth="1.1" />
        <path d="M9 72 c-5 -3 -4 -10 2 -10 c4 0 5 5 1 6" strokeWidth="1.1" />
        <path d="M100 10 c3 4 8 3 8 -1 c0 -3 -4 -3 -4 0" strokeWidth="1" />
      </g>
      <Leaf transform="translate(48 20) rotate(-18) scale(1.25)" />
      <Leaf transform="translate(19 54) rotate(200) scale(1.15)" />
      <Leaf transform="translate(88 15) rotate(14) scale(0.95)" />
      <Leaf transform="translate(10 94) rotate(-165) scale(0.85)" />
      <Grapes transform="translate(24 40)" />
      <circle cx="4" cy="4" r="1.8" className="fill-gold-500" />
    </svg>
  )
}

export function IlluminatedPage({ children, width = 'max-w-md' }: { children: ReactNode; width?: string }) {
  return (
    <div className={`relative w-full ${width} rounded-md border border-sage-300 bg-parchment-50 px-[20px] pt-[60px] pb-[92px] shadow-[0_8px_30px_-12px_rgba(23,41,17,0.35)] sm:px-[48px] sm:pt-[68px] sm:pb-[120px]`}>
      {/* The ruled inner border, a hand's width in from the edge. */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-2.5 rounded-sm border border-sage-200" />
      <Vine className="left-0.5 top-0.5" />
      <Vine className="right-0.5 top-0.5 -scale-x-100" />
      <Vine className="bottom-0.5 left-0.5 -scale-y-100" />
      <Vine className="bottom-0.5 right-0.5 -scale-x-100 -scale-y-100" />
      <div className="relative">{children}</div>
    </div>
  )
}

/** A word whose first letter is an illuminated initial: a gilt-ruled sage
 * square with the letter in gold. Drawn with ::first-letter, so the word is
 * one word of text to a screen reader, to find-in-page and to copy and paste.
 * It never breaks across lines. */
export function IlluminatedInitial({ word }: { word: string }) {
  return (
    <span className="inline-block whitespace-nowrap first-letter:mr-[0.08em] first-letter:rounded-[0.15em] first-letter:border first-letter:border-gold-400 first-letter:bg-sage-600 first-letter:px-[0.18em] first-letter:text-gold-200">
      {word}
    </span>
  )
}

/** A short gilt rule with a small bunch of grapes between its halves,
 * between the title and the form. */
export function Fleuron() {
  return (
    <div aria-hidden="true" className="my-5 flex items-center justify-center gap-3">
      <span className="h-px w-16 bg-gradient-to-r from-transparent to-gold-400" />
      <svg viewBox="-12 -10 48 34" className="h-6 w-9" focusable="false">
        <Leaf transform="translate(2 -1) rotate(-30) scale(0.7)" />
        <Leaf transform="translate(22 -1) rotate(30) scale(0.7)" />
        <Grapes transform="translate(3 4) scale(0.8)" />
      </svg>
      <span className="h-px w-16 bg-gradient-to-l from-transparent to-gold-400" />
    </div>
  )
}
