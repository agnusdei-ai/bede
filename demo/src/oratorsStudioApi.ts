/**
 * Orator's Studio in the public demo: the demo's side of the household app's
 * services/oratorsStudioApi.ts. The routes are the demo visitor's own
 * (`/orators-studio/demo`, demo/src/api.ts); the learner name the shared
 * entry button passes is not used. Nothing is recorded.
 */
import { fetchDemoOratorStatus } from './api'

export * from './oratorsStudioTypes'

export const fetchOratorStatus = (token: string, _student: string) => fetchDemoOratorStatus(token)
