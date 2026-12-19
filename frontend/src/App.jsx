import React, { useState, useEffect, lazy, Suspense } from 'react'
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom'
import LoginModal from './LoginModal'
import WelcomeModal from './WelcomeModal'
import NewUiModal from './NewUiModal'
import Shell from './Shell'
import JobFeed from './screens/JobFeed'
import Resumes from './screens/Resumes'
import ResumeEditor from './screens/ResumeEditor'
import Companies from './screens/Companies'
import Searches from './screens/Searches'
import Applications from './screens/Applications'
import CoverLetters from './screens/CoverLetters'
import CoverLetterEditor from './screens/CoverLetterEditor'
import Persona from './screens/Persona'
import Stats from './screens/Stats'
import Profile from './screens/Profile'
import Settings from './screens/Settings'
import Landing from './screens/Landing'
import axios from 'axios'
import { TitleSync } from './useTitle'
import { alreadyWelcomed, newUiPending, markWelcomed, markNewUiSeen } from './onboarding'
import { ROUTER_BASENAME } from './demoHooks'

// design-base/ (lab pages) is git-ignored and may not exist on a clone.
// import.meta.glob yields an empty map when it matches nothing, so an absent folder costs the two routes rather than breaking the build.
const LAB_PAGES = import.meta.glob('./design-base/*.jsx')
const labRoute = (name, path) => {
  const load = LAB_PAGES[`./design-base/${name}.jsx`]
  if (!load) return null   // folder (or file) absent — no route, no error
  const Page = lazy(load)
  return <Route path={path} element={<Suspense fallback={null}><Page /></Suspense>} />
}

// The overlay storage rules (first-run tour vs upgrade announcement) live in
// onboarding.js, where they are unit-tested.

// `/v2/feed?job=7#x` → `/feed?job=7#x`; bare `/v2` → `/`. Search and hash ride
// along because the query is what the old links actually carried. `/classic/…`
// (the v1 dashboard, removed in 3.0) lands the same way: every v1 path has a twin
// at the root, so `/classic/applications` becomes `/applications`.
function DropPrefix({ prefix }) {
  const { pathname, search, hash } = useLocation()
  const rest = pathname.replace(new RegExp(`^/${prefix}(?=/|$)`), '')
  return <Navigate to={(rest || '/') + search + hash} replace />
}

function AppRoutes({ showLogin, handleLoginSuccess, showWelcome, onCloseWelcome, showNewUi, onCloseNewUi }) {
  const { pathname } = useLocation()
  const isLanding = pathname === '/'

  return (
    <>
      <Routes>
        <Route path="/" element={<Landing />} />
        {/* the app */}
        <Route element={<Shell />}>
          <Route path="/feed" element={<JobFeed />} />
          <Route path="/resumes" element={<Resumes />} />
          <Route path="/resumes/:id" element={<ResumeEditor />} />
          <Route path="/companies" element={<Companies />} />
          <Route path="/searches" element={<Searches />} />
          <Route path="/applications" element={<Applications />} />
          <Route path="/cover-letters" element={<CoverLetters />} />
          <Route path="/cover-letters/:id" element={<CoverLetterEditor />} />
          <Route path="/persona" element={<Persona />} />
          <Route path="/profile" element={<Profile />} />
          <Route path="/stats" element={<Stats />} />
          <Route path="/settings" element={<Settings />} />
        </Route>
        {/* labRoute returns null when design-base/ is absent; React skips a null child. */}
        {labRoute('ToastLab', '/toasts')}
        {labRoute('UiGallery', '/ui')}

        {/* /v2 was the staging prefix while the redesign was built beside v1;
            every screen it named now lives one level up, so old links (and
            bookmarks, and the harness) land on their twin, query and hash intact. */}
        <Route path="/v2" element={<DropPrefix prefix="v2" />} />
        <Route path="/v2/*" element={<DropPrefix prefix="v2" />} />
        {/* /classic was the v1 dashboard, removed in 3.0; old bookmarks keep working. */}
        <Route path="/classic" element={<DropPrefix prefix="classic" />} />
        <Route path="/classic/*" element={<DropPrefix prefix="classic" />} />
        {/* Every v1 root path (/applications, /resumes, …) is now the v2 screen of
            the same name — same feature, new UI — and v1 had no path without a
            twin, so nothing else needs a redirect. Anything left over is a typo
            or a dead bookmark: send it to the feed, not a blank shell. */}
        <Route path="*" element={<Navigate to="/feed" replace />} />
      </Routes>

      {!__DEMO__ && showLogin && !isLanding && <LoginModal onSuccess={handleLoginSuccess} />}
      {showWelcome && !showLogin && !isLanding && (
        <WelcomeModal onClose={onCloseWelcome} />
      )}
      {showNewUi && !showWelcome && !showLogin && !isLanding && (
        <NewUiModal onClose={onCloseNewUi} />
      )}
    </>
  )
}

function App() {
  const [showLogin, setShowLogin] = useState(false)
  // Two ways in, one modal. LoginModal writes the session flag on a successful
  // sign-in (the key-set install), but a keyless first run never sees that
  // modal — so a *first visit* with no `jobnavigator_welcomed` mark shows the
  // onboarding too, which is the install it was written for (R4-T0-02).
  const [showWelcome, setShowWelcome] = useState(() => {
    try { if (sessionStorage.getItem('jn:welcome') === '1') return true } catch { /* ignore */ }
    return !alreadyWelcomed()
  })
  // At most one of the two overlays ever shows. The first-run tour wins: a
  // profile that is BOTH new and carrying a legacy key (the harness seeds an API
  // key into an otherwise empty context) is being onboarded, not upgraded — so
  // this stays unrendered while the tour is up, and dismissing a first-run tour
  // marks it seen (V-01), so a brand-new user never gets the upgrade overlay.
  const [showNewUi, setShowNewUi] = useState(newUiPending)
  // V-01: whether this load is a never-welcomed profile — its tour dismissal also
  // marks the upgrade announcement seen, so a brand-new user never gets it.
  const [firstRun] = useState(() => !alreadyWelcomed())

  // On startup, sync localStorage API key to backend session cookie.
  useEffect(() => {
    if (__DEMO__) return   // the demo has no session, login or PIN
    const key = localStorage.getItem('jobnavigator_api_key') || ''
    axios.post('/api/auth/set-session', { api_key: key }, { withCredentials: true }).catch((err) => {
      if (err.response?.status === 401) setShowLogin(true)
    })
  }, [])

  // Global 401 handler — show login modal when any API call is rejected
  useEffect(() => {
    const handler = () => setShowLogin(true)
    window.addEventListener('jn:unauthorized', handler)
    return () => window.removeEventListener('jn:unauthorized', handler)
  }, [])

  const handleLoginSuccess = () => {
    setShowLogin(false)
    window.location.reload()
  }

  return (
    <BrowserRouter basename={ROUTER_BASENAME}>
      <TitleSync />
      <AppRoutes
        showLogin={showLogin}
        handleLoginSuccess={handleLoginSuccess}
        showWelcome={showWelcome}
        onCloseWelcome={() => {
          // durable, so the tour does not come back on the next visit
          markWelcomed(firstRun)
          if (firstRun) setShowNewUi(false)
          setShowWelcome(false)
        }}
        showNewUi={showNewUi}
        onCloseNewUi={() => {
          markNewUiSeen()
          setShowNewUi(false)
        }}
      />
    </BrowserRouter>
  )
}

export default App
