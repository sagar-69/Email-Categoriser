import React, { useEffect, useRef, useState } from 'react'
import { ArrowRight, ArrowUpRight, LockKeyhole, Mail } from 'lucide-react'
import { call, demoAccount, desktop } from './data'
import Workspace from './Workspace'
import './workspace.css'

export function Brand() {
  return (
    <div className="brand">
      <svg width="33" height="33" viewBox="0 0 36 36" fill="none" aria-hidden="true">
        <rect width="36" height="36" rx="11" fill="#047857" />
        <path d="m7 12 11 8 11-8v13H7z" fill="#bbf7d9" />
        <path d="M7 10h22L18 18z" fill="white" />
        <path d="M7 25l11-8 11 8" fill="white" />
      </svg>
      Inbox Intel
    </div>
  )
}
export default function Session() {
  const [accounts, setAccounts] = useState(() =>
    JSON.parse(sessionStorage.getItem('ii-sessions') || '[]'),
  )
  const [choosing, setChoosing] = useState(false)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const attempt = useRef(0)
  const [remember, setRemember] = useState(false)
  const [resuming, setResuming] = useState(desktop && !accounts.length)
  useEffect(() => {
    if (!resuming) return
    let live = true
    call('desktop/resume')
      .then((res) => {
        if (live && res.accounts?.length) select(res.accounts)
      })
      .catch(() => {})
      .finally(() => {
        if (live) setResuming(false)
      })
    return () => {
      live = false
    }
  }, [resuming])
  async function logout() {
    const current = accounts[0]
    if (desktop && !current.demo) {
      try {
        await call('auth/logout', current.token, {})
      } catch {
        setError('Could not turn off automatic sign-in. Reconnect to update this setting.')
      }
    }
    select(accounts.slice(1))
  }
  function select(next) {
    attempt.current++
    setAccounts(next)
    sessionStorage.setItem('ii-sessions', JSON.stringify(next.filter((a) => !a.demo)))
    setChoosing(false)
    setPending(false)
    setError('')
  }
  function signIn(a) {
    select([a, ...accounts.filter((b) => b.email !== a.email && !b.demo)])
  }
  async function connect() {
    setError('')
    setPending(true)
    const n = ++attempt.current
    const popup = desktop ? null : window.open('about:blank', '_blank')
    try {
      const { ticket, url } = await call('auth/login', null, { remember })
      if (n !== attempt.current) return
      if (url) {
        if (!popup) throw Error('Allow pop-ups to open Google sign-in.')
        popup.opener = null
        popup.location.replace(url)
      }
      for (let i = 0; i < 300 && n === attempt.current; i++) {
        await new Promise((done) => setTimeout(done, 1000))
        const a = await call('auth/session', null, { ticket })
        if (n !== attempt.current) return
        if (a.error) throw Error(a.error)
        if (!a.pending) {
          signIn(a)
          return
        }
      }
      throw Error('Sign-in expired. Try again.')
    } catch (e) {
      if (n === attempt.current) {
        popup?.close()
        setError(e.message)
        setPending(false)
      }
    }
  }
  const a = accounts[0]
  if (resuming)
    return (
      <main className="signin">
        <Brand />
      </main>
    )
  if (a && !choosing)
    return (
      <Workspace
        key={a.email}
        {...{ accounts, signIn }}
        account={a}
        add={() => setChoosing(true)}
        logout={logout}
      />
    )
  return (
    <main className="signin">
      <section className="welcome">
        <Brand />
        <div className="cover">
          <div className="eyebrow">Your daily briefing</div>
          <h1>
            A clearer inbox.
            <br />A calmer day.
          </h1>
        </div>
        <div className="join">
          <h2>Welcome to Inbox Intel</h2>
          <p>Find deadlines, keep track of replies and turn important messages into tasks.</p>
          {pending ? (
            <>
              <p role="status">Finish signing in with Google in your browser.</p>
              <button
                onClick={() => {
                  attempt.current++
                  setPending(false)
                }}
              >
                Cancel sign-in
              </button>
            </>
          ) : (
            <>
              {desktop && (
                <label>
                  <input type="checkbox" checked={remember} onChange={() => setRemember(!remember)} />{' '}
                  Remember this account on this device
                </label>
              )}
              <button className="primary" onClick={connect}>
                <Mail />
                Continue with Google
                <ArrowUpRight />
              </button>
              <button onClick={() => (a ? setChoosing(false) : signIn(demoAccount))}>
                {a ? 'Return to inbox' : 'Try the demo inbox'}
                <ArrowRight />
              </button>
            </>
          )}
          {error && (
            <p role="alert" className="danger">
              {error === 'Failed to fetch'
                ? 'Start the local API to connect Gmail. Demo mode works offline.'
                : error}
            </p>
          )}
          <details>
            <summary>First-time setup</summary>
            <p>
              Place your Google OAuth client file at ~/.inbox-intel/credentials.json. Use a Desktop client
              for the installed app. For local AI, install{' '}
              <a href="https://ollama.com/download">Ollama</a> and choose a model in Settings.
            </p>
          </details>
          <small>
            <LockKeyhole /> Email stored on this device · Local AI via Ollama
          </small>
        </div>
      </section>
    </main>
  )
}
