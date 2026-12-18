import { useState } from 'react'
import { login } from '../auth'

export default function Login({ onLogin }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      onLogin(await login(username, password))
    } catch (err) {
      setError(err.name === 'NotAuthorizedException' ? 'Wrong username or password.' : err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="login">
      <section className="login-card">
        <p className="eyebrow">Hyderabad cold-wave relief · night shift</p>
        <h1 className="brand-big">Blanket<span>Run</span></h1>
        <p className="login-lede">
          One live board for relief hubs, night shelters and volunteers. A claim either reserves the blankets
          atomically or is refused on the spot, with alternatives. Nobody drives to an empty shelf.
        </p>
        <form onSubmit={submit} className="login-form">
          <label>
            Username
            <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required autoFocus />
          </label>
          <label>
            Password
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
          </label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="btn btn-primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
        </form>
        <p className="login-foot">Accounts are issued by coordinators (Amazon Cognito, no self sign-up). Demo logins are in the README.</p>
      </section>
    </main>
  )
}
