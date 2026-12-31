/** True for an address only the computer itself can open (localhost). A link
 *  or QR code made from one never works on a tablet. */
export function isThisComputerOnly(hostname: string): boolean {
  const host = hostname.toLowerCase().replace(/^\[|\]$/g, '')
  return host === 'localhost' || host.endsWith('.localhost') || host === '::1' || /^127\./.test(host)
}
