/**
 * Shared Bede™ brand mark. Centralized so the trademark symbol and the
 * Agnus Dei Technologies, LLC attribution stay consistent everywhere the
 * Bede name or logo appears as a brand, rather than being retyped per page.
 */

export function BedeWordmark({ className = '' }: { className?: string }) {
  return (
    <span className={className}>
      Bede<TrademarkSup />
    </span>
  )
}

/** The ™ set tight against the word: raised with a relative offset rather
 * than `vertical-align: super`, which in a large heading opened a visible
 * gap ("Bede  ™") and pushed the line height up. */
export function TrademarkSup() {
  return <sup className="relative -top-[0.9em] ml-[0.04em] align-baseline text-[0.4em] font-normal leading-none">™</sup>
}

export function AgnusDeiMark({ className = 'w-10 h-10' }: { className?: string }) {
  return <img src="/agnus-dei-emblem.webp" alt="Agnus Dei Technologies" className={className} />
}

export function AgnusDeiLogo({ className = 'h-8' }: { className?: string }) {
  return <img src="/agnus-dei-logo.webp" alt="Agnus Dei Technologies" className={className} />
}

export function TrademarkNotice({ className = '' }: { className?: string }) {
  return (
    <p className={`text-[11px] text-gray-400 leading-relaxed ${className}`}>
      Bede™ and the Agnus Dei logo are trademarks of Agnus Dei Technologies, LLC.
    </p>
  )
}
