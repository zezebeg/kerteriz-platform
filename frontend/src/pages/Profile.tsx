import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, unwrap, type Schemas } from '../api/client'
import { LlmTaskPanel } from '../components/LlmTaskPanel'
import { PageHeader } from '../components/ui'
import { SearchQueries } from '../components/SearchQueries'
import { SourceSettings } from '../components/SourceSettings'
import { supabase } from '../lib/supabase'

type Profile = Schemas['ProfileOut']
type Item = Schemas['ItemOut']
type Kind = Schemas['ItemIn']['kind']

const KIND_LABELS: Record<Kind, string> = {
  experience: 'Deneyim',
  education: 'Eğitim',
  skill: 'Beceri',
  certification: 'Sertifika',
  language: 'Dil',
  project: 'Proje',
}

const list = (s: string) =>
  s
    .split(',')
    .map((x) => x.trim())
    .filter(Boolean)

export function ProfilePage() {
  const [tab, setTab] = useState<Tab>(() => {
    const h = window.location.hash.slice(1)
    return TABS.some((t) => t.id === h) ? (h as Tab) : 'info'
  })
  useEffect(() => {
    window.history.replaceState(null, '', `#${tab}`)
  }, [tab])
  const profile = useQuery({
    queryKey: ['profile'],
    queryFn: async () => unwrap(await api.GET('/profile')),
  })
  if (profile.isPending) return <p className="muted">Yükleniyor…</p>
  if (profile.error) return <p className="error">{profile.error.message}</p>
  return (
    <>
      <PageHeader
        title="Profil"
        subtitle="Puanlama, sıralama ve belge üretimi bu bilgilere dayanır. Ne kadar eksiksizse öneriler o kadar isabetli olur."
      />
      <div className="tabs" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            className={tab === t.id ? 'active' : undefined}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>
      {tab === 'info' && (
        <>
          <CvImport />
          <ProfileForm profile={profile.data} />
        </>
      )}
      {tab === 'items' && <Items />}
      {tab === 'search' && (
        <>
          <SearchQueries />
          <SourceSettings />
        </>
      )}
      {tab === 'account' && (
        <>
          <ContactForm profile={profile.data} />
          <ChangePassword />
        </>
      )}
    </>
  )
}

const TABS = [
  { id: 'info', label: 'Temel bilgiler' },
  { id: 'items', label: 'Deneyim ve beceriler' },
  { id: 'search', label: 'Arama ve kaynaklar' },
  { id: 'account', label: 'İletişim ve hesap' },
] as const
type Tab = (typeof TABS)[number]['id']

function ProfileForm({ profile }: { profile: Profile }) {
  const qc = useQueryClient()
  const [f, setF] = useState({
    full_name: profile.full_name ?? '',
    headline_tr: profile.headline_tr ?? '',
    headline_en: profile.headline_en ?? '',
    summary_tr: profile.summary_tr ?? '',
    target_roles: profile.target_roles.join(', '),
    target_locations: profile.target_locations.join(', '),
    remote_preference: profile.remote_preference,
  })
  useEffect(() => {
    setF((old) => ({ ...old, full_name: profile.full_name ?? old.full_name }))
  }, [profile.full_name])
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PATCH('/profile', {
          body: {
            ...f,
            target_roles: list(f.target_roles),
            target_locations: list(f.target_locations),
          },
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['profile'] }),
  })
  const field = (key: keyof typeof f, label: string, long = false) => (
    <label className={long ? 'wide' : undefined}>
      {label}
      {long ? (
        <textarea rows={3} value={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.value })} />
      ) : (
        <input value={f[key]} onChange={(e) => setF({ ...f, [key]: e.target.value })} />
      )}
    </label>
  )
  return (
    <section className="panel">
      <h2>Temel bilgiler</h2>
      <p className="hint">Hedef roller arama sorgusu olarak da kullanılır.</p>
      <div className="form-grid">
      {field('full_name', 'Ad soyad')}
      {field('headline_tr', 'Başlık (TR)')}
      {field('headline_en', 'Başlık (EN)')}
      {field('target_roles', 'Hedef roller (virgülle)')}
      {field('target_locations', 'Konum tercihleri (virgülle)')}
      <label>
        Çalışma şekli
        <select
          value={f.remote_preference}
          onChange={(e) => setF({ ...f, remote_preference: e.target.value as Profile['remote_preference'] })}
        >
          <option value="unknown">Fark etmez</option>
          <option value="remote">Uzaktan</option>
          <option value="hybrid">Hibrit</option>
          <option value="onsite">Ofiste</option>
        </select>
      </label>
      {field('summary_tr', 'Özet (TR)', true)}
      </div>
      <button type="button" onClick={() => save.mutate()} disabled={save.isPending}>Kaydet</button>
      {save.isSuccess && <span className="ok"> Kaydedildi</span>}
      {save.error && <p className="error">{save.error.message}</p>}
    </section>
  )
}

function ContactForm({ profile }: { profile: Profile }) {
  const qc = useQueryClient()
  const [c, setC] = useState({
    email: profile.contact?.email ?? '',
    phone: profile.contact?.phone ?? '',
    city: profile.contact?.city ?? '',
    linkedin_url: profile.contact?.linkedin_url ?? '',
  })
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PUT('/profile/contact', {
          body: Object.fromEntries(Object.entries(c).filter(([, v]) => v.trim())),
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['profile'] }),
  })
  return (
    <section className="panel">
      <h2>İletişim bilgileri</h2>
      <p className="hint">Şifreli saklanır ve yapay zekâ istemlerine hiç girmez.</p>
      <div className="form-grid">
      {(['email', 'phone', 'city', 'linkedin_url'] as const).map((k) => (
        <label key={k}>
          {{ email: 'E-posta', phone: 'Telefon', city: 'Şehir', linkedin_url: 'LinkedIn' }[k]}
          <input value={c[k]} onChange={(e) => setC({ ...c, [k]: e.target.value })} />
        </label>
      ))}
      </div>
      <button type="button" onClick={() => save.mutate()} disabled={save.isPending}>Kaydet</button>
      {save.isSuccess && <span className="ok"> Kaydedildi</span>}
      {save.error && <p className="error">{save.error.message}</p>}
    </section>
  )
}

function Items() {
  const qc = useQueryClient()
  const items = useQuery({
    queryKey: ['items'],
    queryFn: async () => unwrap(await api.GET('/profile/items')),
  })
  const [draft, setDraft] = useState({ kind: 'experience' as Kind, title: '', org: '', text: '', skills: '', start: '', end: '' })
  const add = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST('/profile/items', {
          body: {
            kind: draft.kind,
            data: { title: draft.title, organization: draft.org || undefined },
            text_tr: draft.text || null,
            skills: list(draft.skills),
            start_date: draft.start || null,
            end_date: draft.end || null,
          },
        }),
      ),
    onSuccess: () => {
      setDraft({ ...draft, title: '', org: '', text: '', skills: '', start: '', end: '' })
      void qc.invalidateQueries({ queryKey: ['items'] })
    },
  })
  const remove = useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.DELETE('/profile/items/{item_id}', { params: { path: { item_id: id } } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['items'] }),
  })
  return (
    <section className="panel">
      <h2>Deneyim, eğitim ve beceriler</h2>
      {items.data?.length === 0 && <p className="muted">Henüz öğe yok. CV yükleyebilir ya da elle ekleyebilirsin.</p>}
      <h3 style={{ marginTop: '1rem' }}>Yeni öğe ekle</h3>
      <ul className="items">
        {items.data?.map((it: Item) => (
          <li key={it.id}>
            <span className="badge info">{KIND_LABELS[it.kind]}</span>
            <strong>{String(it.data?.title ?? '')}</strong>
            {it.data?.organization ? <span className="muted">{String(it.data.organization)}</span> : null}
            {it.start_date && <span className="muted"> ({it.start_date} – {it.end_date ?? 'halen'})</span>}
            {(it.skills ?? []).length > 0 && <span className="muted"> · {(it.skills ?? []).join(', ')}</span>}
            <button type="button" className="link" style={{ color: 'var(--danger)' }} onClick={() => remove.mutate(it.id)}>Sil</button>
          </li>
        ))}
      </ul>
      <div className="grid">
        <select value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value as Kind })}>
          {Object.entries(KIND_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <input placeholder="Unvan / ad" value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
        <input placeholder="Kurum" value={draft.org} onChange={(e) => setDraft({ ...draft, org: e.target.value })} />
        <input type="date" value={draft.start} onChange={(e) => setDraft({ ...draft, start: e.target.value })} />
        <input type="date" value={draft.end} onChange={(e) => setDraft({ ...draft, end: e.target.value })} />
        <input placeholder="Beceriler (virgülle)" value={draft.skills} onChange={(e) => setDraft({ ...draft, skills: e.target.value })} />
      </div>
      <textarea rows={2} placeholder="Açıklama" value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} />
      <button type="button" style={{ marginTop: '0.6rem' }} disabled={!draft.title || add.isPending} onClick={() => add.mutate()}>Ekle</button>
      {add.error && <p className="error">{add.error.message}</p>}
    </section>
  )
}

/** parse_cv çıktısı: taslak. Kullanıcı "Profile ekle" demeden hiçbir şey kaydedilmez. */
type CvDraft = {
  full_name: string | null
  headline: string | null
  summary: string | null
  language: 'tr' | 'en'
  items: { kind: Kind; title: string | null; organization: string | null; start: string | null; end: string | null; text: string | null; skills: string[] }[]
}

const toDate = (d: string | null) => (d ? (d.length === 4 ? `${d}-01-01` : `${d}-01`) : null)

function CvImport() {
  const qc = useQueryClient()
  const [task, setTask] = useState<Schemas['TaskOut'] | null>(null)
  const upload = useMutation({
    mutationFn: async (file: File) =>
      unwrap(
        await api.POST('/profile/cv', {
          body: { file: '' },
          bodySerializer: () => {
            const fd = new FormData()
            fd.append('file', file)
            return fd
          },
        }),
      ),
    onSuccess: (r) => setTask(r.llm_task),
  })
  const draft = task?.status === 'completed' ? (task.output as unknown as CvDraft) : null
  const apply = useMutation({
    mutationFn: async (d: CvDraft) => {
      const lang = d.language
      unwrap(
        await api.PATCH('/profile', {
          body: {
            full_name: d.full_name,
            [`headline_${lang}`]: d.headline,
            [`summary_${lang}`]: d.summary,
          },
        }),
      )
      for (const it of d.items) {
        unwrap(
          await api.POST('/profile/items', {
            body: {
              kind: it.kind,
              data: { title: it.title ?? '', organization: it.organization ?? undefined },
              [`text_${lang}`]: it.text,
              skills: it.skills,
              start_date: toDate(it.start),
              end_date: toDate(it.end),
            },
          }),
        )
      }
    },
    onSuccess: () => {
      setTask(null)
      void qc.invalidateQueries()
    },
  })
  return (
    <section className="panel">
      <h2>CV'den doldur</h2>
      <p className="hint">PDF, DOCX ya da TXT yükle; ayrıştırılan taslağı onaylamadan profile hiçbir şey eklenmez.</p>
      <input
        type="file"
        accept=".pdf,.docx,.txt"
        onChange={(e) => e.target.files?.[0] && upload.mutate(e.target.files[0])}
      />
      {upload.isPending && <p>Yükleniyor…</p>}
      {upload.error && <p className="error">{upload.error.message}</p>}
      {task && task.status !== 'completed' && <LlmTaskPanel task={task} onDone={setTask} />}
      {draft && (
        <div>
          <p>
            Taslak hazır: <strong>{draft.full_name}</strong>, {draft.items.length} öğe. Kontrol et ve
            uygun bulursan profile ekle (sonra tek tek düzenleyebilirsin).
          </p>
          <ul className="items">
            {draft.items.map((it, i) => (
              <li key={i}>
                <strong>{KIND_LABELS[it.kind]}</strong> {it.title}
                {it.organization && ` @ ${it.organization}`}
              </li>
            ))}
          </ul>
          <button type="button" onClick={() => apply.mutate(draft)} disabled={apply.isPending}>
            Taslağı profile ekle
          </button>
          <button type="button" className="secondary" onClick={() => setTask(null)}>Vazgeç</button>
          {apply.error && <p className="error">{apply.error.message}</p>}
        </div>
      )}
    </section>
  )
}

function ChangePassword() {
  const [password, setPassword] = useState('')
  const [message, setMessage] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function save(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    const { error } = await supabase.auth.updateUser({ password })
    setBusy(false)
    setMessage(error ? error.message : 'Şifren değiştirildi.')
    if (!error) setPassword('')
  }

  return (
    <section className="panel">
      <h2>Şifreyi değiştir</h2>
      <p className="hint">En az 8 karakter.</p>
      <form onSubmit={save} className="row" style={{ maxWidth: '32rem' }}>
        <input
          type="password"
          required
          minLength={8}
          placeholder="Yeni şifre (en az 8 karakter)"
          autoComplete="new-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <button type="submit" disabled={busy}>Kaydet</button>
      </form>
      {message && <p className="muted">{message}</p>}
    </section>
  )
}
