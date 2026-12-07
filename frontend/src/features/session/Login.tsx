import { Alert, Button, Stack, TextField } from '@mui/material'
import type { FormEvent } from 'react'
import { Navigate, useSearchParams } from 'react-router-dom'
import { messageFor } from '../../shared/http'
import { useSignIn } from './queries'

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

export function Login({ authenticated }: { authenticated: boolean }) {
  const [query] = useSearchParams()
  const signIn = useSignIn()
  if (authenticated) return <Navigate to={safeDestination(query.get('next'))} replace />

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (signIn.isPending) return
    const form = new FormData(event.currentTarget)
    signIn.mutate({ username: String(form.get('username') ?? ''), password: String(form.get('password') ?? '') })
  }

  return <section className="login">
    <h1>Sign in</h1>
    <p>Use the local operator credentials printed when the demo loads.</p>
    <Stack component="form" onSubmit={submit} spacing={2} alignItems="flex-start">
      {signIn.error && <Alert severity="error">{messageFor(signIn.error, 'Could not sign in. Try again.')}</Alert>}
      <TextField id="username" label="Username" name="username" autoComplete="username" required autoFocus/>
      <TextField id="password" label="Password" name="password" type="password" autoComplete="current-password" required/>
      <Button type="submit" disabled={signIn.isPending}>{signIn.isPending ? 'Signing in…' : 'Sign in'}</Button>
    </Stack>
  </section>
}
