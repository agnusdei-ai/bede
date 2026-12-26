import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { MAX_UPLOAD_FILES } from '../utils/uploadParts'

/**
 * The pages chosen so far for an upload: how many of the most allowed, a way
 * to take one out (a screenshot picked by mistake) and a way to start over.
 * The mirror in demo/src/PickedFiles.tsx differs only in its import.
 */
export default function PickedFiles({ files, onRemove, onClear }: {
  files: { name: string }[]
  onRemove: (index: number) => void
  onClear: () => void
}) {
  const { t } = useTranslation()
  if (!files.length) return null
  return (
    <div className="space-y-1">
      <p role="status" className="text-xs text-gray-500">{t('uploadFiles.count', { count: files.length, max: MAX_UPLOAD_FILES })}</p>
      <ul className="space-y-1">
        {files.map((file, index) => (
          <li key={`${file.name}-${index}`} className="flex items-center justify-between gap-2 text-xs text-gray-700">
            <span className="min-w-0 truncate">{file.name}</span>
            <button type="button" onClick={() => onRemove(index)}
              aria-label={t('uploadFiles.remove', { name: file.name })}
              className="flex min-h-[44px] min-w-[44px] shrink-0 items-center justify-center rounded-lg text-gray-600 hover:bg-gray-100">
              <X size={16} aria-hidden="true" />
            </button>
          </li>
        ))}
      </ul>
      <button type="button" onClick={onClear}
        className="min-h-[44px] rounded-lg px-3 text-xs font-medium text-navy-700 hover:bg-gray-100">
        {t('uploadFiles.clear')}
      </button>
    </div>
  )
}
