import { useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useSearchParams } from 'react-router-dom'
import { ApiError, api, sessionExpired } from './api'
import type { Session } from './contracts'
import { LoadError, Loading } from './ui'
import { Today } from './Today'
import { Pipeline } from './Pipeline'
import { Company } from './Company'
import { Operations } from './Operations'
import './workspace.css'

function safeDestination(next: string | null) {
  if (!next?.startsWith('/') || next.startsWith('//')) return '/'
  try {
    const url = new URL(next, window.location.origin)
    if (url.origin === window.location.origin && url.pathname !== '/login/') {
      return url.pathname + url.search + url.hash
    }
  } catch {
    return '/'
  }
  return '/'
}

function App() {
  const [session, setSession] = useState<Session>()
  const [problem, setProblem] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [signingOut, setSigningOut] = useState(false)
  const [signOutError, setSignOutError] = useState('')
  const location = useLocation()

  useEffect(() => {
    const controller = new AbortController()
    api<Session>('/api/session/', { signal: controller.signal }).then(
      result => { if (!controller.signal.aborted) setSession(result) },
      () => { if (!controller.signal.aborted) setProblem('Could not connect to the workspace.') },
    )
    return () => controller.abort()
  }, [attempt])

  useEffect(() => {
    function refreshSession() {
      setSession(undefined)
      setAttempt(count => count + 1)
    }
    window.addEventListener(sessionExpired, refreshSession)
    return () => window.removeEventListener(sessionExpired, refreshSession)
  }, [])

  useEffect(() => {
    const path = location.pathname
    const name = path === '/' ? 'Today' : path === '/login/' ? 'Sign in' :
      path === '/operations/' ? 'Operations' : path === '/pipeline/' ? 'Pipeline' : 'Company'
    document.title = name + ' | Calibre GTM'
  }, [location.pathname])

  async function signOut(event: FormEvent) {
    event.preventDefault()
    setSigningOut(true)
    setSignOutError('')
    try {
      setSession(await api<Session>('/api/session/', { method: 'DELETE', csrf: session?.csrf_token }))
    } catch (error) {
      setSignOutError(error instanceof ApiError ? error.message : 'Could not sign out. Try again.')
    } finally {
      setSigningOut(false)
    }
  }

  function protectedScreen(screen: ReactNode) {
    if (session?.authenticated) return screen
    const next = location.pathname + location.search + location.hash
    return <Navigate to={'/login/?next=' + encodeURIComponent(next)} replace />
  }

  return <>
    <header className="masthead">
      <div className="frame bar">
        <Link className="brand" to="/">Calibre<span>GTM</span></Link>
        {session?.authenticated && <>
          <nav aria-label="Workspace">
            <Link to="/" aria-current={location.pathname === '/' ? 'page' : undefined}>Today</Link>
            <Link to="/pipeline/" aria-current={location.pathname === '/pipeline/' || location.pathname.startsWith('/companies/') ? 'page' : undefined}>Pipeline</Link>
            <Link to="/operations/" aria-current={location.pathname === '/operations/' ? 'page' : undefined}>Operations</Link>
          </nav>
          <form className="signout" onSubmit={signOut}><button disabled={signingOut} className="quiet">Sign out</button></form>
        </>}
        <span className="mode">Synthetic preview</span>
      </div>
    </header>
    <main className="frame">
      {signOutError && <p role="alert" className="held-text">{signOutError}</p>}
      {problem ? <LoadError error={problem} retry={() => { setProblem(''); setAttempt(count => count + 1) }} /> :
       !session ? <Loading /> :
       <Routes>
         <Route path="/login/" element={<Login session={session} setSession={setSession} />} />
         <Route path="/" element={protectedScreen(<Today csrf={session.csrf_token} />)} />
         <Route path="/pipeline/" element={protectedScreen(<Pipeline />)} />
         <Route path="/companies/:companyId/" element={protectedScreen(<Company />)} />
         <Route path="/operations/" element={protectedScreen(<Operations />)} />
         <Route path="*" element={protectedScreen(<><h1>Page unavailable</h1><Link to="/">Back to Today</Link></>)} />
       </Routes>}
    </main>
  </>
}

function Login({ session, setSession }: { session: Session; setSession: (value: Session) => void }) {
  const [query] = useSearchParams()
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  if (session.authenticated) return <Navigate to={safeDestination(query.get('next'))} replace />

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setNotice('')
    try {
      setSession(await api<Session>('/api/session/', {
        method: 'POST', csrf: session.csrf_token, data: { username: form.get('username'), password: form.get('password') },
      }))
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : 'Could not sign in. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return <section className="login">
    <h1>Sign in</h1>
    <p>Use the local operator credentials printed when the demo loads.</p>
    {notice && <p role="alert" className="held-text">{notice}</p>}
    <form onSubmit={signIn}>
      <p><label htmlFor="username">Username</label><input id="username" name="username" autoComplete="username" required autoFocus /></p>
      <p><label htmlFor="password">Password</label><input id="password" name="password" type="password" autoComplete="current-password" required /></p>
      <button disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
    </form>
  </section>
}

createRoot(document.getElementById('root')!).render(<BrowserRouter><App /></BrowserRouter>)
