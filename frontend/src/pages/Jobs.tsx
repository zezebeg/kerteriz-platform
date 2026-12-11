import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import { api, unwrap, type Schemas } from '../api/client'
import { LlmTaskPanel } from '../components/LlmTaskPanel'
import { IconBriefcase, IconPlus, IconRefresh, IconSearch, IconTarget, IconTrash } from '../components/Icons'
import { EmptyState, PageHeader, ScorePill } from '../components/ui'

export const VERDICT_LABELS: Record<string, string> = {
  recommend: 'Öner',
  review: 'Sen bak',
  skip: 'Atla',
}

export const REMOTE_LABELS: Record<string, string> = {
  remote: 'Uzaktan',
  hybrid: 'Hibrit',
  onsite: 'Ofiste',
}

export const SOURCE_LABELS: Record<string, string> = {
  manual: 'Elle',
  jooble: 'Jooble',
  greenhouse: 'Greenhouse',
  lever: 'Lever',
  ashby: 'Ashby',
  careerjet: 'Careerjet',
  smartrecruiters: 'SmartRecruiters',
  remotive: 'Remotive',
  himalayas: 'Himalayas',
  jobicy: 'Jobicy',
  remoteok: 'Remote OK',
  arbeitnow: 'Arbeitnow',
}

export function JobsPage() {
  const qc = useQueryClient()
  const [text, setText] = useState('')
  const [url, setUrl] = useState('')
  const [task, setTask] = useState<Schemas['TaskOut'] | null>(null)

  const add = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST('/jobs', { body: { text, url: url.trim() || null } })),
    onSuccess: (r) => {
      setText('')
      setUrl('')
      setTask(r.llm_task)
      void qc.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
  const scan = useMutation({
    mutationFn: async () => unwrap(await api.POST('/scans')),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['jobs'] }),
  })
  return (
    <>
      <PageHeader
        title="İlanlar"
        subtitle="Kaynaklardan toplanan ve elle eklediğin tüm ilanlar. Seçip toplu puanlayabilir ya da silebilirsin."
        actions={
          <button type="button" disabled={scan.isPending} onClick={() => scan.mutate()}>
            <IconRefresh size={16} />
            {scan.isPending ? 'Taranıyor…' : 'Şimdi tara'}
          </button>
        }
      />

      <div className="cols">
        <section className="panel">
          <h2>İlan ekle</h2>
          <p className="hint">Metni yapıştır; ilan ayrıştırılır ve listene eklenir.</p>
          <textarea rows={5} placeholder="İlan metnini buraya yapıştır" value={text} onChange={(e) => setText(e.target.value)} />
          <div className="row" style={{ marginTop: '0.6rem' }}>
            <input placeholder="İlan bağlantısı (isteğe bağlı)" value={url} onChange={(e) => setUrl(e.target.value)} />
            <button type="button" disabled={text.trim().length < 50 || add.isPending} onClick={() => add.mutate()}>
              <IconPlus size={16} />
              Ekle ve ayrıştır
            </button>
          </div>
          {add.error && <p className="error">{add.error.message}</p>}
        </section>

        <section className="panel">
          <h2>Kaynak taraması</h2>
          <p className="hint">
            <Link to="/profile#search">Profil → Arama ve kaynaklar</Link> bölümünde açtığın kaynaklardan, arama sorgularına uyan ilanları toplar.
          </p>
          {scan.error && <p className="error">{scan.error.message}</p>}
          {!scan.data && !scan.error && (
            <EmptyState icon={<IconSearch />} title={scan.isPending ? 'Kaynaklar taranıyor…' : 'Henüz bu oturumda tarama yapılmadı'}>
              {scan.isPending ? 'Bu birkaç saniye sürebilir.' : 'Yukarıdaki “Şimdi tara” ile başlat.'}
            </EmptyState>
          )}
          {scan.data && (
            <>
              <p className="ok">✓ {scan.data.new_jobs} yeni ilan eklendi.</p>
              <ul className="items">
                {scan.data.runs.map((r) => (
                  <li key={r.id}>
                    <span className="src">{SOURCE_LABELS[r.source_id] ?? r.source_id}</span>
                    <span>
                      {r.cards_collected} ilan bulundu, <strong>{r.new_jobs} yeni</strong>
                    </span>
                    {(r.skipped_senior ?? 0) > 0 && <span className="muted small">{r.skipped_senior} kıdemli ilan alınmadı</span>}
                    {r.error && <span className="error small">{r.error}</span>}
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      </div>

      {task && <LlmTaskPanel task={task} onDone={() => setTask(null)} />}

      <JobList />

    </>
  )
}

const PAGE_SIZES = [25, 50, 100] as const
const MAX_SCORE = 50 // sunucu tek görevde en fazla 50 ilan puanlar

type JobRow = Schemas['JobSummary']

/** İlan listesi: sayfalama, filtreler, toplu seçim (tümü / Shift+tık aralık), toplu puanla ve sil. */
function JobList() {
  const qc = useQueryClient()
  const [page, setPage] = useState(0)
  const [pageSize, setPageSize] = useState<number>(25)
  const [source, setSource] = useState('')
  const [hideSenior, setHideSenior] = useState(true)
  // Seçim sayfalar arasında korunur: id → puanlanabilir mi (başlığı/metni var mı)
  const [selected, setSelected] = useState<Map<string, boolean>>(new Map())
  const [anchor, setAnchor] = useState<number | null>(null)
  const [tasks, setTasks] = useState<Schemas['TaskOut'][]>([])

  const query = { limit: pageSize, offset: page * pageSize, source: source || null, hide_senior: hideSenior }
  const jobs = useQuery({
    queryKey: ['jobs', query],
    queryFn: async () => unwrap(await api.GET('/jobs', { params: { query } })),
    placeholderData: keepPreviousData,
  })
  const rows = jobs.data?.items ?? []
  const total = jobs.data?.total ?? 0
  const pages = Math.max(1, Math.ceil(total / pageSize))
  // Silmeden sonra sayfa boş kaldıysa son dolu sayfaya dön
  useEffect(() => {
    if (jobs.data && page > 0 && page >= pages) setPage(pages - 1)
  }, [jobs.data, page, pages])
  const scorable = (j: JobRow) => !!(j.parsed_at || j.title)
  const scoreIds = [...selected].filter(([, ok]) => ok).map(([id]) => id)

  const resetPage = <T,>(set: (v: T) => void) => (v: T) => {
    set(v)
    setPage(0)
    setAnchor(null)
  }

  const toggle = (index: number, shift: boolean) => {
    const next = new Map(selected)
    const target = rows[index]
    const on = !next.has(target.id)
    // Shift+tık: son tıklanan satırdan bu satıra kadar hepsi aynı duruma gelir
    const [from, to] = shift && anchor !== null ? [Math.min(anchor, index), Math.max(anchor, index)] : [index, index]
    for (const j of rows.slice(from, to + 1)) {
      if (on) next.set(j.id, scorable(j))
      else next.delete(j.id)
    }
    setSelected(next)
    setAnchor(index)
  }
  const allOnPage = rows.length > 0 && rows.every((j) => selected.has(j.id))
  const togglePage = () => {
    const next = new Map(selected)
    for (const j of rows) {
      if (allOnPage) next.delete(j.id)
      else next.set(j.id, scorable(j))
    }
    setSelected(next)
  }

  const score = useMutation({
    mutationFn: async () => unwrap(await api.POST('/jobs/score', { body: { job_ids: scoreIds } })),
    onSuccess: (created) => {
      setSelected(new Map())
      setTasks((old) => [...old, created])
    },
  })
  const remove = useMutation({
    mutationFn: async () => {
      const ids = [...selected.keys()]
      let deleted = 0
      for (let i = 0; i < ids.length; i += 200) {
        deleted += unwrap(await api.POST('/jobs/delete', { body: { job_ids: ids.slice(i, i + 200) } })).deleted
      }
      return deleted
    },
    onSuccess: () => {
      setSelected(new Map())
      setAnchor(null)
      void qc.invalidateQueries({ queryKey: ['jobs'] })
    },
  })

  return (
    <>
      {tasks.map((t, i) => (
        <LlmTaskPanel
          key={t.id}
          task={t}
          onDone={() => {
            setTasks((old) => old.filter((x) => x.id !== t.id))
            void qc.invalidateQueries({ queryKey: ['jobs'] })
          }}
          scrollIntoView={i === 0}
        />
      ))}

      <section className="panel flush">
        <div className="panel-head">
          <div>
            <h2>Listem</h2>
            <p className="muted small">{total} ilan · İpucu: Shift basılıyken tıklayarak aralık seçebilirsin.</p>
          </div>
          <div className="row">
            <select value={source} onChange={(e) => resetPage(setSource)(e.target.value)}>
              <option value="">Tüm kaynaklar</option>
              {Object.entries(SOURCE_LABELS).map(([id, label]) => (
                <option key={id} value={id}>{label}</option>
              ))}
            </select>
            <label className="row check">
              <input type="checkbox" checked={hideSenior} onChange={(e) => resetPage(setHideSenior)(e.target.checked)} />
              Kıdemlileri gizle
            </label>
          </div>
        </div>

        <div className={`toolbar${selected.size > 0 ? ' selecting' : ''}`}>
          <div className="row">
            <strong>{selected.size} seçili</strong>
            {selected.size > 0 && (
              <button type="button" className="link" onClick={() => setSelected(new Map())}>
                Seçimi temizle
              </button>
            )}
          </div>
          <div className="row">
            <button type="button" disabled={scoreIds.length === 0 || scoreIds.length > MAX_SCORE || score.isPending} onClick={() => score.mutate()}>
              <IconTarget size={16} />
              Seçilenleri puanla ({scoreIds.length})
            </button>
            <button
              type="button"
              className="danger"
              disabled={selected.size === 0 || remove.isPending}
              onClick={() => {
                if (window.confirm(`${selected.size} ilan silinsin mi? Bu geri alınamaz.`)) remove.mutate()
              }}
            >
              <IconTrash size={16} />
              Sil
            </button>
          </div>
        </div>
        {(scoreIds.length > MAX_SCORE || selected.size > scoreIds.length || score.error || remove.error || jobs.error) && (
          <div style={{ padding: '0 1.4rem' }}>
            {scoreIds.length > MAX_SCORE && (
              <p className="error">
                Tek seferde en fazla {MAX_SCORE} ilan puanlanabilir; {scoreIds.length - MAX_SCORE} ilanın seçimini kaldır.
              </p>
            )}
            {selected.size > scoreIds.length && (
              <p className="muted small">Ayrıştırılmamış {selected.size - scoreIds.length} ilan puanlamaya girmez (silinebilir).</p>
            )}
            {score.error && <p className="error">{score.error.message}</p>}
            {remove.error && <p className="error">{remove.error.message}</p>}
            {jobs.error && <p className="error">{jobs.error.message}</p>}
          </div>
        )}

        <div className="table-wrap">
          <table className="cards">
            <thead>
              <tr>
                <th style={{ width: '2.5rem' }}>
                  <input type="checkbox" title="Bu sayfadakilerin hepsi" checked={allOnPage} onChange={togglePage} />
                </th>
                <th>İlan</th><th>Konum</th><th>Kaynak</th><th>Skor</th><th>Karar</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((j, i) => (
                <tr key={j.id} className={selected.has(j.id) ? 'selected' : undefined}>
                  <td className="check">
                    <input
                      type="checkbox"
                      checked={selected.has(j.id)}
                      onChange={() => undefined}
                      onClick={(e) => toggle(i, e.shiftKey)}
                    />
                  </td>
                  <td>
                    <Link className="job-title" to={`/jobs/${j.id}`}>{j.title ?? '(ayrıştırılmadı)'}</Link>
                    {j.company && <div className="muted small">{j.company}</div>}
                  </td>
                  <td data-label="Konum">
                    {j.location ?? '–'}
                    {j.remote_type && j.remote_type !== 'unknown' && j.remote_type !== 'onsite' && REMOTE_LABELS[j.remote_type] !== j.location && (
                      <div className="muted small">{REMOTE_LABELS[j.remote_type] ?? j.remote_type}</div>
                    )}
                  </td>
                  <td data-label="Kaynak">{(j.sources ?? []).map((x) => <span key={x} className="src">{SOURCE_LABELS[x] ?? x}</span>)}</td>
                  <td data-label="Skor"><ScorePill value={j.total_score} /></td>
                  <td data-label="Karar">{j.verdict ? <span className={`badge ${j.verdict}`}>{VERDICT_LABELS[j.verdict]}</span> : <span className="muted">–</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {total === 0 && !jobs.isPending && (
          <EmptyState icon={<IconBriefcase />} title="Bu filtreyle ilan yok">
            “Şimdi tara” ile kaynakları tara ya da bir ilan metni yapıştır.
          </EmptyState>
        )}

        <div className="table-foot">
          <span className="muted small">
            {total === 0 ? '0' : `${page * pageSize + 1}–${Math.min(total, (page + 1) * pageSize)}`} / {total} ilan
          </span>
          <div className="row">
            <select value={pageSize} onChange={(e) => resetPage(setPageSize)(Number(e.target.value))}>
              {PAGE_SIZES.map((n) => (
                <option key={n} value={n}>Sayfada {n}</option>
              ))}
            </select>
            <button type="button" className="secondary" disabled={page === 0} onClick={() => { setPage(page - 1); setAnchor(null) }}>
              ‹ Önceki
            </button>
            <span className="small">
              {page + 1} / {pages}
            </span>
            <button type="button" className="secondary" disabled={page + 1 >= pages} onClick={() => { setPage(page + 1); setAnchor(null) }}>
              Sonraki ›
            </button>
          </div>
        </div>
      </section>
    </>
  )
}
