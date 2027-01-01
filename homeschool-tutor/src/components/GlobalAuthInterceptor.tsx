/**
 * One place that turns a 401 from anywhere in the app into a clean logout.
 *
 * Same technique as ElevationPrompt.tsx (which does this for 403s): wrap
 * window.fetch once at the root, so no individual call site has to know
 * that a rejected token means "start over at the login screen."
 *
 * Lived inside App.tsx until it grew a rule worth testing — see the token
 * check below, which is the difference between explaining a real session
 * expiry and telling a parent something false about why their password
 * didn't work.
 */
import { useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { useSessionStore } from '../store/sessionStore'
import { setLogoutNotice } from '../utils/logoutNotice'
import { trackRequest } from '../services/openSessions'

/**
 * Endpoints whose 401 means "that credential was wrong", NOT "your session
 * is over" — the distinction this whole component turns on.
 *
 * Every one of these VERIFIES a freshly-typed secret against a session
 * that is still perfectly valid. Treating their 401 as an expiry ends a
 * live session over a typo and then explains it with something false.
 *
 * /auth/elevate is the one that bites hardest, and it is invisible without
 * testing the two root fetch wrappers together: ElevationPrompt calls
 * elevateSession() from inside its own modal, so that request travels this
 * same wrapper. A parent mistyping their password in a step-up prompt was
 * logged out of the app entirely and told their session had expired. See
 * interceptorComposition.test.tsx.
 *
 * The MFA verify pair is the same shape one step earlier: a wrong TOTP
 * code or a failed security-key ceremony must leave the parent_pending
 * token intact so ParentMfaVerification can say "try again" and mean it,
 * rather than silently discarding the token its retry depends on.
 */
const CREDENTIAL_CHECK_PATHS = [
  // A wrong PIN or password is answered on the sign-in page itself. Navigating
  // to '/' here dropped ?returnTo=, and with it the child's name from a
  // tablet link, so the next, correct PIN was refused too.
  '/auth/login',
  '/auth/elevate',
  '/mfa/totp/authenticate/verify',
  '/mfa/webauthn/authenticate/verify',
  // The sign-in being ended had already ended. By now somebody else may be
  // signed in here, and it says nothing about them.
  '/auth/logout',
]

function tokenSentWith([input, init]: Parameters<typeof fetch>): string | null {
  const headers = init?.headers ?? (input instanceof Request ? input.headers : undefined)
  return new Headers(headers).get('Authorization')?.replace(/^Bearer /i, '') ?? null
}

export default function GlobalAuthInterceptor() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const logout = useSessionStore((s) => s.logout)
  // navigate changes identity on every route change. Wrapping again each time
  // would restore the fetch captured here and drop ElevationPrompt's wrapper,
  // so the wrap happens once and reads the latest through refs.
  const latest = useRef({ navigate, logout, pathname })
  latest.current = { navigate, logout, pathname }

  useEffect(() => {
    const originalFetch = window.fetch.bind(window)

    window.fetch = async (...args) => {
      const request = originalFetch(...args)
      trackRequest(request)
      const response = await request
      if (response.status === 401) {
        const url = typeof args[0] === 'string' ? args[0] : (args[0] as Request).url
        const isCredentialCheck = CREDENTIAL_CHECK_PATHS.some((p) => url.includes(p))
        if (!isCredentialCheck && (url.startsWith('/api/') || url.includes(window.location.host))) {
          // Only claim a session EXPIRED if there was one. A wrong password
          // at the login screen is a 401 too, and it lands here — without
          // this check it would put "your session expired" on screen next to
          // the real "incorrect password", telling the parent a second,
          // false thing about why their login didn't work. Read through
          // getState() rather than a subscribed value: this closure is built
          // once, when the effect runs, and a subscribed token would be the
          // value from that moment rather than from the moment of the 401.
          const current = useSessionStore.getState().token
          const signedIn = !!current
          // A late answer to an earlier sign-in's request says nothing about
          // the person signed in now.
          const sentWith = tokenSentWith(args)
          if (sentWith && sentWith !== current) return response
          // Nobody is signed in and this is the sign-in page: the page (or its
          // voice check) says what happened. Navigating would drop ?returnTo=,
          // and with it the child's name from a tablet link.
          if (!signedIn && latest.current.pathname === '/') return response
          if (signedIn) setLogoutNotice('session-expired')
          latest.current.logout()
          latest.current.navigate('/', { replace: true })
        }
      }
      return response
    }

    return () => {
      window.fetch = originalFetch
    }
  }, [])

  return null
}
