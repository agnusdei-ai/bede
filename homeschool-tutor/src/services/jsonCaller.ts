/**
 * The small authenticated JSON request helper that Orator's Studio and
 * recitation practice each used to carry an identical copy of.
 */
import { ApiRequestError } from '../utils/requestFailure'

/** A request helper for one API area. A failed request throws
 *  ApiRequestError with the status, named for `label`. */
export function jsonCaller(base: string, label: string) {
  return async function call<T>(token: string, path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(`${base}${path}`, {
      ...init,
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, ...(init?.headers ?? {}) },
    })
    if (!res.ok) throw new ApiRequestError(res.status, `${label} request failed (${res.status})`)
    return res.json() as Promise<T>
  }
}

/** A learner's name as one path segment. */
export const who = (name: string) => encodeURIComponent(name)
