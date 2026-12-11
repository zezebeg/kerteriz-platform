import { useState, type FormEvent, type ReactNode } from 'react'
import { IconFile, IconSearch, IconShield, IconTarget, Logo } from '../components/Icons'
import { useRecovery } from '../auth'
import { supabase } from '../lib/supabase'

export function Login() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [message, setMessage] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function forgot() {
    if (!email) {
      setMessage('Önce e-posta adresini yaz.')
      return
    }
    setBusy(true)
    setMessage(null)
    const { error } = await supabase.auth.resetPasswordForEmail(email, { redirectTo: window.location.origin })
    setBusy(false)
    setMessage(error ? error.message : 'Şifre sıfırlama bağlantısı e-postana gönderildi.')
  }

  async function run(kind: 'in' | 'up', e?: FormEvent) {
    e?.preventDefault()
    setBusy(true)
    setMessage(null)
    const { error } =
      kind === 'in'
        ? await supabase.auth.signInWithPassword({ email, password })
        : await supabase.auth.signUp({ email, password })
    setBusy(false)
    if (error) setMessage(error.message)
    else if (kind === 'up') setMessage('Kayıt alındı. E-postandaki doğrulama bağlantısına tıkla.')
  }

  return (
    <AuthLayout>
      <h1>Hoş geldin</h1>
      <p className="muted">Hesabına giriş yap ya da yeni bir hesap oluştur.</p>
      <form onSubmit={(e) => run('in', e)}>
        <label>
          E-posta
          <input type="email" required autoComplete="email" placeholder="ad@ornek.com" value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label>
          Şifre
          <input
            type="password"
            required
            minLength={8}
            autoComplete="current-password"
            placeholder="En az 8 karakter"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <button type="submit" disabled={busy}>Giriş yap</button>
        <div className="auth-alt">
          <button type="button" className="link" disabled={busy} onClick={() => void forgot()}>
            Şifremi unuttum
          </button>
          <span className="muted">
            Hesabın yok mu?
            <button type="button" className="link" disabled={busy} onClick={() => run('up')}>
              Kayıt ol
            </button>
          </span>
        </div>
        {message && <p className={/gönderildi|alındı/.test(message) ? 'ok' : 'error'}>{message}</p>}
      </form>
    </AuthLayout>
  )
}

const FEATURES = [
  { icon: IconSearch, title: 'İlanları tek yerde topla', text: 'Jooble, Careerjet, ATS ve uzaktan iş panoları tek tıkla taranır.' },
  { icon: IconTarget, title: 'Profiline göre sırala', text: 'Anlam benzerliği ve gerekçeli uyum skoru ile en uygun ilanlar öne çıkar.' },
  { icon: IconFile, title: 'Belgeni butonla hazırla', text: 'İlana özel CV, ön yazı ve mail taslağı; Word ya da PDF olarak.' },
  { icon: IconShield, title: 'Verin güvende', text: 'Satır düzeyinde erişim kuralları ve şifrelenmiş iletişim bilgileri.' },
]

function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="auth">
      <section className="auth-brand">
        <div className="brand">
          <Logo size={44} />
          <div>
            <div className="brand-name">Kerteriz</div>
            <div className="brand-tag">Başvuru asistanı</div>
          </div>
        </div>
        <div className="auth-hero">
          <h2>Profilini ilanlara göre konumlandır.</h2>
          <p>Bilinen noktalara bakarak yön bulmak gibi: Kerteriz, beğendiğin ilanları referans alıp sana en uygun fırsatları gösterir.</p>
          <ul className="features">
            {FEATURES.map(({ icon: Icon, title, text }) => (
              <li key={title}>
                <span className="f-icon"><Icon /></span>
                <div>
                  <strong>{title}</strong>
                  <span>{text}</span>
                </div>
              </li>
            ))}
          </ul>
        </div>
        <div className="auth-foot">© 2026 Kerteriz</div>
      </section>
      <section className="auth-form">
        <div className="auth-card">{children}</div>
      </section>
    </div>
  )
}

/** E-postadaki sıfırlama bağlantısıyla gelen kullanıcı yeni şifresini belirler. */
export function NewPassword() {
  const { endRecovery } = useRecovery()
  const [password, setPassword] = useState('')
  const [message, setMessage] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function save(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    const { error } = await supabase.auth.updateUser({ password })
    setBusy(false)
    if (error) setMessage(error.message)
    else endRecovery()
  }

  return (
    <AuthLayout>
      <h1>Yeni şifre</h1>
      <p className="muted">Hesabın için yeni bir şifre belirle.</p>
      <form onSubmit={save}>
        <label>
          Yeni şifre (en az 8 karakter)
          <input type="password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        <button type="submit" disabled={busy}>Kaydet</button>
        {message && <p className="error">{message}</p>}
      </form>
    </AuthLayout>
  )
}
