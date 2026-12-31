import { Suspense, lazy } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router'
import AppShell from './guards/AppShell'
import ElevationPrompt from './components/ElevationPrompt'
import GlobalAuthInterceptor from './components/GlobalAuthInterceptor'
import ErrorBoundary from './components/ErrorBoundary'
import OfflineBanner from './components/OfflineBanner'
import Login from './pages/Login'
import { useSessionStore } from './store/sessionStore'
import { AgnusDeiMark, BedeWordmark } from './components/BedeMark'

// Login is eager — it's the universal entry point for every user, parent and
// child alike. Everything past it is route-split so a child's tablet never
// downloads the parent-only setup/dashboard/progress/sandbox screens before
// reaching /session.
const ParentSetup = lazy(() => import('./pages/ParentSetup'))
const PodDashboard = lazy(() => import('./pages/PodDashboard'))
const Progress = lazy(() => import('./pages/Progress'))
const Sandbox = lazy(() => import('./pages/Sandbox'))
const TutorSession = lazy(() => import('./pages/TutorSession'))
const EducatorDesk = lazy(() => import('./pages/EducatorDesk'))
const EducatorEnroll = lazy(() => import('./pages/EducatorEnroll'))
const ClassroomSetup = lazy(() => import('./pages/ClassroomSetup'))
const AdultEnroll = lazy(() => import('./pages/AdultEnroll'))
const AdultRecover = lazy(() => import('./pages/AdultRecover'))
const TodayPlan = lazy(() => import('./pages/TodayPlan'))

function RouteFallback() {
  return (
    <div className="min-h-screen bg-gradient-to-br from-parchment-100 via-sage-50 to-madder-100 flex items-center justify-center">
      <div className="text-center">
        <AgnusDeiMark className="w-16 h-16 mx-auto mb-4 animate-pulse-soft" />
        <p className="text-sage-600 font-display text-lg font-semibold">
          <BedeWordmark />
        </p>
      </div>
    </div>
  )
}

function RequireAuth({
  children,
  allowedRole,
}: {
  children: React.ReactNode
  allowedRole?: 'parent' | 'child' | 'educator'
}) {
  const { token, role } = useSessionStore()
  const location = useLocation()

  if (!token) {
    // Preserve the full path + query so student URLs survive the login redirect
    const returnTo = encodeURIComponent(location.pathname + location.search)
    return <Navigate to={`/?returnTo=${returnTo}`} replace />
  }
  if (allowedRole && role !== allowedRole) {
    return <Navigate to={role === 'parent' ? '/setup' : role === 'educator' ? '/classroom' : '/session'} replace />
  }
  return <>{children}</>
}

export default function App() {
  return (
    <BrowserRouter>
      <OfflineBanner />
      <ErrorBoundary>
        <AppShell>
          <GlobalAuthInterceptor />
          <ElevationPrompt />
          <Suspense fallback={<RouteFallback />}>
            <Routes>
              <Route path="/" element={<Login />} />
              <Route path="/educator-enroll" element={<EducatorEnroll />} />
              <Route path="/adult-enroll" element={<AdultEnroll />} />
              <Route path="/adult-recover" element={<AdultRecover />} />
              <Route
                path="/setup"
                element={
                  <RequireAuth allowedRole="parent">
                    <ParentSetup />
                  </RequireAuth>
                }
              />
              <Route
                path="/pod"
                element={
                  <RequireAuth allowedRole="parent">
                    <PodDashboard />
                  </RequireAuth>
                }
              />
              <Route path="/today" element={<RequireAuth allowedRole="parent"><TodayPlan /></RequireAuth>} />
              <Route
                path="/progress"
                element={
                  <RequireAuth allowedRole="parent">
                    <Progress />
                  </RequireAuth>
                }
              />
              <Route
                path="/session"
                element={
                  <RequireAuth>
                    <TutorSession />
                  </RequireAuth>
                }
              />
              <Route
                path="/sandbox"
                element={
                  <RequireAuth allowedRole="parent">
                    <Sandbox />
                  </RequireAuth>
                }
              />
              <Route path="/classroom" element={<RequireAuth allowedRole="educator"><EducatorDesk /></RequireAuth>} />
              <Route path="/lesson-planner" element={<RequireAuth allowedRole="educator"><Sandbox educatorPlanning /></RequireAuth>} />
              <Route path="/classroom-setup" element={<RequireAuth allowedRole="parent"><ClassroomSetup /></RequireAuth>} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Suspense>
        </AppShell>
      </ErrorBoundary>
    </BrowserRouter>
  )
}
