import { useCallback, useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { ApiError, call, EXPIRED, expired, explain } from './api'
import { chatId, draft } from './memory'
import { ChatPage } from './pages/chat'
import { ConnectPage } from './pages/connect'
import { GroupPage } from './pages/group'
import { HomePage } from './pages/home'
import { OrdersPage } from './pages/orders'
import { ProfilePage, SetupPage } from './pages/profile'
import { SignInPage } from './pages/sign-in'
import type { Me } from './types'

const TITLES: Record<string, string> = { '/home': 'Home', '/connect': 'Connect', '/orders': 'Your orders', '/profile': 'Your profile', '/group': 'Group order', '/login': 'Log in' }

/** A few addresses, each a normal page load, so there is no router. */
export function App() {
  const [me, setMe] = useState<Me | null | undefined>()
  const [note, setNote] = useState('')
  const [problem, setProblem] = useState('')
  const path = location.pathname
  const invited = path === '/group' && location.hash.length > 1 // a friend needs no account

  const load = useCallback(() => {
    setProblem('')
    call<Me>('/api/me').then(setMe, (error) => {
      if (error instanceof ApiError && error.kind === 'expired') setMe(null)
      else setProblem(explain(error))
    })
  }, [])
  useEffect(() => {
    load()
    const gone = () => setMe((now) => {
      if (now) setNote(EXPIRED) // not on a first visit, when there was no session to lose
      return null
    })
    expired.addEventListener('expired', gone)
    return () => expired.removeEventListener('expired', gone)
  }, [load])
  useEffect(() => {
    document.title = `${(me === null && !invited ? 'Log in' : TITLES[path]) ?? 'Chat'} | Twiggy Genie`
  }, [me, path, invited])

  const enter = (next: Me) => {
    setNote('')
    setMe(next)
    if (path === '/login') history.replaceState(null, '', '/home')
  }
  const logOut = async () => {
    try {
      await call('/api/web/logout', { method: 'POST' })
      chatId.set('')
      draft.set('')
      location.assign('/login')
    } catch (error) {
      setProblem(explain(error))
    }
  }

  if (problem) {
    return (
      <main className="grid min-h-dvh place-content-center justify-items-center gap-4 p-6 text-center">
        <p role="alert">{problem}</p>
        <Button onClick={load}>Try again</Button>
      </main>
    )
  }
  if (me === undefined) return <p role="status" className="grid min-h-dvh place-content-center text-muted-foreground">Opening…</p>
  if (invited) return <GroupPage key={me?.email ?? ''} me={me} onLogOut={logOut} />
  if (me === null) return <SignInPage note={note} onEnter={enter} />
  if (!me.profile.diet || !me.profile.city) return <SetupPage me={me} onSaved={enter} />
  if (path === '/group') return <GroupPage key={me.email} me={me} onLogOut={logOut} />
  if (path === '/orders') return <OrdersPage onLogOut={logOut} />
  if (path === '/profile') return <ProfilePage me={me} onSaved={setMe} onLogOut={logOut} />
  if (path === '/connect') return <ConnectPage me={me} onLogOut={logOut} />
  if (path === '/login') history.replaceState(null, '', '/home')
  if (path === '/home' || path === '/login') return <HomePage me={me} onLogOut={logOut} />
  return <ChatPage me={me} onLogOut={logOut} />
}
