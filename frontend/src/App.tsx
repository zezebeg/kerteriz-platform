import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { BrowserRouter, Navigate, NavLink, Outlet, Route, Routes } from 'react-router'
import { api, unwrap } from './api/client'
import { useState } from 'react'
import { IconBell, IconBriefcase, IconClipboard, IconLogout, IconMenu, IconSparkles, IconUser, IconX, Logo } from './components/Icons'
import { AuthProvider, signOut, useRecovery, useSession } from './auth'
import { ApplicationsPage, RemindersPage } from './pages/Applications'
import { JobDetailPage } from './pages/JobDetail'
import { JobsPage } from './pages/Jobs'
import { Login, NewPassword } from './pages/Login'
import { ProfilePage } from './pages/Profile'
import { RecommendationsPage } from './pages/Recommendations'

const queryClient = new QueryClient({ defaultOptions: { queries: { retry: 1 } } })

const NAV = [
  { to: '/recommendations', label: 'Önerilen', icon: IconSparkles },
  { to: '/jobs', label: 'İlanlar', icon: IconBriefcase },
  { to: '/applications', label: 'Başvurular', icon: IconClipboard },
  { to: '/reminders', label: 'Hatırlatıcılar', icon: IconBell },
  { to: '/profile', label: 'Profil', icon: IconUser },
] as const

/** Üstte sabit menü çubuğu; dar ekranda menü düğmesiyle açılır. */
function Layout() {
  const session = useSession()
  const email = session?.user.email ?? ''
  const [open, setOpen] = useState(false)
  const due = useQuery({
    queryKey: ['reminders', 'due'],
    queryFn: async () => unwrap(await api.GET('/reminders', { params: { query: { due: true } } })),
  })
  const count = due.data?.length ?? 0
  return (
    <div className="shell">
      <header className="topbar">
        <div className="topbar-inner">
          <NavLink to="/recommendations" className="brand" onClick={() => setOpen(false)}>
            <Logo size={34} />
            <span className="brand-name">Kerteriz</span>
          </NavLink>
          <nav className={`nav${open ? ' open' : ''}`}>
            {NAV.map(({ to, label, icon: Icon }) => (
              <NavLink key={to} to={to} className="nav-item" onClick={() => setOpen(false)}>
                <Icon size={17} />
                {label}
                {to === '/reminders' && count > 0 && <span className="count">{count}</span>}
              </NavLink>
            ))}
            <button type="button" className="nav-item logout-mobile" onClick={() => void signOut()}>
              <IconLogout size={17} />
              Çıkış yap
            </button>
          </nav>
          <div className="user">
            <span className="avatar" title={email}>{(email[0] ?? '?').toUpperCase()}</span>
            <span className="who-mail" title={email}>{email}</span>
            <button type="button" className="icon-btn" title="Çıkış yap" onClick={() => void signOut()}>
              <IconLogout size={16} />
              <span>Çıkış</span>
            </button>
          </div>
          <button
            type="button"
            className="menu-btn"
            aria-label="Menü"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            {open ? <IconX /> : <IconMenu />}
          </button>
        </div>
      </header>
      <main>
        <Outlet />
      </main>
    </div>
  )
}

function Gate() {
  const session = useSession()
  const { recovering } = useRecovery()
  if (session === undefined) return <main className="narrow"><p className="muted">Yükleniyor…</p></main>
  if (recovering) return <NewPassword />
  if (session === null) return <Login />
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/recommendations" element={<RecommendationsPage />} />
        <Route path="/jobs" element={<JobsPage />} />
        <Route path="/jobs/:jobId" element={<JobDetailPage />} />
        <Route path="/applications" element={<ApplicationsPage />} />
        <Route path="/reminders" element={<RemindersPage />} />
        <Route path="/profile" element={<ProfilePage />} />
        <Route path="*" element={<Navigate to="/jobs" replace />} />
      </Route>
    </Routes>
  )
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <Gate />
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  )
}
