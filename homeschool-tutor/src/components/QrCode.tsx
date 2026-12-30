import { useMemo } from 'react'
import { encode } from 'uqr'

/** A QR code drawn on this device. The text (a sign-in key, a child's link)
 *  is never sent to a QR service. Always black on white with a four-square
 *  margin, which phone cameras need whatever the page's own colors are. */
export default function QrCode({ text, label }: { text: string; label: string }) {
  const { size, path } = useMemo(() => {
    const qr = encode(text, { ecc: 'M', border: 4 })
    const path = qr.data
      .map((row, y) => row.map((dark, x) => (dark ? `M${x} ${y}h1v1h-1z` : '')).join(''))
      .join('')
    return { size: qr.size, path }
  }, [text])
  return (
    <svg role="img" aria-label={label} viewBox={`0 0 ${size} ${size}`} shapeRendering="crispEdges"
      className="block mx-auto w-full max-w-[14rem] rounded-lg border border-navy-100">
      <rect width={size} height={size} fill="#fff" />
      <path d={path} fill="#000" />
    </svg>
  )
}
