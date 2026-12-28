import { IssueBadge } from '../features/crm/Issues'
import { Alert, Button, Snackbar } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { lazy, Suspense, useEffect } from 'react'
import type { ReactNode } from 'react'
import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { deskQuery } from '../features/dialer/queries'
import { sessionQuery, useSignOut } from '../features/session/queries'
import { useWorkUi } from '../features/today/workUi'
import { messageFor } from '../shared/http'
import { LoadError, Loading } from '../shared/ui'

const Drupal = lazy(() => import('../features/screening/Drupal'))
const Ownership = lazy(() => import('../features/screening/Ownership'))
const Screening = lazy(() => import('../features/screening/Screening').then(module => ({ default: module.Screening })))
const ScreeningLog = lazy(() => import('../features/screening/CompanyIntake').then(module => ({ default: module.ScreeningLog })))
const ApolloCandidates = lazy(() => import('../features/screening/CompanyIntake').then(module => ({ default: module.ApolloCandidates })))
const ManualCompanyReview = lazy(() => import('../features/screening/CompanyIntake').then(module => ({ default: module.ManualCompanyReview })))
const Today = lazy(() => import('../features/today/Today').then(module => ({ default: module.Today })))
const Company = lazy(() => import('../features/company/Company').then(module => ({ default: module.Company })))
const Operations = lazy(() => import('../features/operations/Operations').then(module => ({ default: module.Operations })))
const Settings = lazy(() => import('../features/settings/Settings').then(module => ({ default: module.Settings })))
const Login = lazy(() => import('../features/session/Login').then(module => ({ default: module.Login })))

const LinkedIn = lazy(() => import('../features/linkedin/LinkedIn').then(module => ({ default: module.LinkedIn })))

const Blog = lazy(() => import('../features/blog/Blog').then(module => ({ default: module.Blog })))

const Networking = lazy(() => import('../features/networking/Networking').then(module => ({ default: module.Networking })))

const CRM = lazy(() => import('../features/crm/CRM').then(module => ({ default: module.CRM })))

export function App() {
  const session = useQuery(sessionQuery)
  const signOut = useSignOut()
  const dialer = useQuery({...deskQuery, enabled: Boolean(session.data?.authenticated), refetchInterval: false})
  const location = useLocation()
  const notice = useWorkUi(state => state.notice)
  const dismiss = useWorkUi(state => state.dismiss)

  useEffect(() => {
    const path = location.pathname
    const name = path === '/' ? 'Today' : path === '/login/' ? 'Sign in' : path.startsWith('/crm') ? 'CRM' :
      path === '/screening/results/' ? 'Screening results' : path === '/screening/excluded/' ? 'Excluded companies' :
      path === '/screening/apollo-candidates/' ? 'Apollo candidates' :
      path === '/screening/drupal/' ? 'Drupal 7 migration' : path === '/screening/ownership/' ? 'Ownership verification' : path === '/screening/manual-review/' ? 'Manual company review' :
      path === '/screening/' ? 'Screening' : path === '/linkedin/' ? 'LinkedIn Content' : path.startsWith('/blog/') ? 'Blog' : path === '/networking/' ? 'Networking' : path === '/operations/' ? 'Operations' : path === '/settings/' ? 'Settings' : 'Company'
    document.title = name + ' | Calibre GTM'
  }, [location.pathname])

  function protectedScreen(screen: ReactNode) {
    if (session.data?.authenticated) return screen
    const next = location.pathname + location.search + location.hash
    return <Navigate to={'/login/?next=' + encodeURIComponent(next)} replace />
  }

  return <>
    <header className="masthead">
      <div className="frame bar">
        <Link className="brand" to="/">Calibre<span>GTM</span></Link>
        {session.data?.authenticated && <>
          <nav aria-label="Workspace">
            <Link to="/" aria-current={location.pathname === '/' ? 'page' : undefined}>Today</Link>
            <Link to="/crm/main/" aria-current={location.pathname.startsWith('/crm') || location.pathname.startsWith('/companies/') ? 'page' : undefined}>CRM</Link>
            <Link to="/linkedin/" aria-current={location.pathname === '/linkedin/' ? 'page' : undefined}>LinkedIn Content</Link>
            <Link to="/screening/" aria-current={location.pathname === '/screening/' ? 'page' : undefined}>Screening</Link>
            <Link to="/blog/" aria-current={location.pathname.startsWith('/blog/') ? 'page' : undefined}>Blog</Link>
            <Link to="/networking/" aria-current={location.pathname === '/networking/' ? 'page' : undefined}>Networking</Link>
            <Link to="/operations/" aria-current={location.pathname === '/operations/' ? 'page' : undefined}>Operations</Link>
            <Link to="/settings/" aria-current={location.pathname === '/settings/' ? 'page' : undefined}>Settings</Link>
            <IssueBadge/>
          </nav>
          <div className="signout"><Button variant="outlined" disabled={signOut.isPending} onClick={() => signOut.mutate()}>Sign out</Button></div>
        </>}
        <span className="mode">{dialer.data?.mode === 'controlled' ? 'Controlled voice test' :
          dialer.data?.mode === 'live' && dialer.data.enabled ? 'Live voice enabled' : 'Synthetic preview'}</span>
      </div>
    </header>
    <main className="frame">
      {signOut.error && <Alert severity="error">{messageFor(signOut.error, 'Could not sign out. Try again.')}</Alert>}
      {session.data?.authenticated && notice &&
        <Snackbar open anchorOrigin={{ vertical: 'bottom', horizontal: 'left' }}>
          <Alert variant="filled" severity={notice.severity} onClose={dismiss}>{notice.message}</Alert>
        </Snackbar>}
      {session.error ? <LoadError error={messageFor(session.error, 'Could not connect to the workspace.')} retry={() => void session.refetch()}/> :
       !session.data ? <Loading /> :
       <Suspense fallback={<Loading/>}><Routes>
         <Route path="/login/" element={<Login authenticated={session.data.authenticated}/>} />
         <Route path="/" element={protectedScreen(<Today />)} />
         <Route path="/screening/drupal/" element={protectedScreen(<Drupal />)} />
         <Route path="/screening/ownership/" element={protectedScreen(<Ownership />)} />
         <Route path="/screening/results/" element={protectedScreen(<ScreeningLog />)} />
         <Route path="/screening/excluded/" element={protectedScreen(<ScreeningLog excluded />)} />
         <Route path="/screening/apollo-candidates/" element={protectedScreen(<ApolloCandidates />)} />
         <Route path="/screening/manual-review/" element={protectedScreen(<ManualCompanyReview />)} />
         <Route path="/screening/" element={protectedScreen(<Screening />)} />
         <Route path="/companies/:companyId/" element={protectedScreen(<Company />)} />
         <Route path="/linkedin/" element={protectedScreen(<LinkedIn />)} />
         <Route path="/blog/:articleId?/" element={protectedScreen(<Blog />)} />
         <Route path="/networking/" element={protectedScreen(<Networking />)} />
         <Route path="/operations/" element={protectedScreen(<Operations />)} />
         <Route path="/settings/" element={protectedScreen(<Settings />)} />
         <Route path="/crm/:section?/" element={protectedScreen(<CRM />)} />
         <Route path="*" element={protectedScreen(<><h1>Page unavailable</h1><Link to="/">Back to Today</Link></>)} />
       </Routes></Suspense>}
    </main>
  </>
}
