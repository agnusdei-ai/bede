/**
 * Reading a chosen file into the bare base64 the API expects, the same shape
 * the handwriting canvas sends. One copy for Practice Coach, the quiz
 * builder and the teacher's quiz studio, which each used to carry their own.
 */

/** A data: URL from FileReader becomes the bare base64 after its comma. */
export function toBase64Payload(dataUrl: string): string {
  const comma = dataUrl.indexOf(',')
  return comma >= 0 ? dataUrl.slice(comma + 1) : dataUrl
}

/** Reads a file on this device as bare base64. Nothing leaves the device. */
export function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(toBase64Payload(String(reader.result)))
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })
}
