import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useState, type CSSProperties } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { api, unwrap, type Schemas } from '../api/client'
import { DocumentPrint } from '../components/DocumentPrint'
import { LlmTaskPanel } from '../components/LlmTaskPanel'
import { IconBuilding, IconCheck, IconExternal, IconFile, IconMapPin, IconTarget, IconTrash, IconX } from '../components/Icons'
import { EmptyState, PageHeader } from '../components/ui'
import { REMOTE_LABELS, SOURCE_LABELS, VERDICT_LABELS } from './Jobs'

const SCORE_LABELS: Record<string, [string, number]> = {
  required_skills: ['Zorunlu beceriler', 40],
  role: ['Rol', 20],
  seniority: ['Kıdem', 15],
  preferred_skills: ['Tercih edilen beceriler', 10],
  location: ['Konum', 10],
  language: ['Dil', 5],
}
const PRINT_NAMES = { cv: 'CV', cover_letter: 'On-yazi', email: 'Mail' } as const
const DOC_LABELS = { cv: 'CV', cover_letter: 'Ön yazı', email: 'Mail taslağı' } as const
const DOC_TASKS = { cv: 'generate_cv', cover_letter: 'generate_cover_letter', email: 'generate_email' } as const
type Task = Schemas['TaskOut']

export function JobDetailPage() {
  const { jobId = '' } = useParams()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const path = { params: { path: { job_id: jobId } } }
  const job = useQuery({ queryKey: ['job', jobId], queryFn: async () => unwrap(await api.GET('/jobs/{job_id}', path)) })
  const score = useQuery({
    queryKey: ['score', jobId],
    queryFn: async () => {
      const r = await api.GET('/jobs/{job_id}/score', path)
      return r.response.status === 404 ? null : unwrap(r)
    },
  })
  const docs = useQuery({
    queryKey: ['docs', jobId],
    queryFn: async () => unwrap(await api.GET('/jobs/{job_id}/documents', path)),
  })
  // Bu ilana bağlı, cevap bekleyen yapay zekâ görevleri. Sunucudan okunur ki sayfa
  // yenilense de "istemi kopyala / cevabı yapıştır" paneli kaybolmasın.
  const openKey = ['tasks', jobId, 'open']
  const openTasks = useQuery({
    queryKey: openKey,
    queryFn: async () =>
      unwrap(
        await api.GET('/llm-tasks', {
          params: { query: { job_id: jobId, status: 'awaiting_response' } },
        }),
      ),
  })
  const latestOpen = (name: string) => openTasks.data?.find((t) => t.task === name)
  const [focusTaskId, setFocusTaskId] = useState<string | null>(null)
  const [notice, setNotice] = useState<{ task: string; text: string } | null>(null)
  const [language, setLanguage] = useState<'tr' | 'en'>('tr')

  const taskCreated = (t: Task) => {
    setNotice(null)
    if (t.status === 'awaiting_response') {
      // Liste yeniden çekilmeden panel hemen görünsün
      qc.setQueryData<Task[]>(openKey, (old) => [t, ...(old ?? []).filter((x) => x.id !== t.id)])
      setFocusTaskId(t.id)
    }
    void qc.invalidateQueries({ queryKey: ['tasks', jobId] })
    void qc.invalidateQueries({ queryKey: ['docs', jobId] })
    void qc.invalidateQueries({ queryKey: ['score', jobId] })
  }
  const taskDone = (t: Task) => {
    setFocusTaskId(null)
    setNotice({ task: t.task, text: `✓ ${TASK_DONE[t.task] ?? 'Görev tamamlandı'}.` })
  }

  const scoreIt = useMutation({
    mutationFn: async () => unwrap(await api.POST('/jobs/score', { body: { job_ids: [jobId] } })),
    onSuccess: taskCreated,
  })
  const generate = useMutation({
    mutationFn: async (kind: keyof typeof DOC_LABELS) =>
      unwrap(await api.POST('/jobs/{job_id}/documents', { ...path, body: { kind, language } })),
    onSuccess: taskCreated,
  })
  const scoreTask = latestOpen('score_match') ?? latestOpen('parse_job')
  const docTasks = (Object.keys(DOC_TASKS) as (keyof typeof DOC_TASKS)[])
    .map((k) => latestOpen(DOC_TASKS[k]))
    .filter((t): t is Task => !!t)
  const apply = useMutation({
    mutationFn: async () => unwrap(await api.POST('/applications', { body: { job_id: jobId, status: 'applied' } })),
    onSuccess: () => navigate('/applications'),
  })
  const remove = useMutation({
    mutationFn: async () => unwrap(await api.DELETE('/jobs/{job_id}', path)),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['jobs'] })
      navigate('/jobs')
    },
  })

  if (job.isPending) return <p className="muted">Yükleniyor…</p>
  if (job.error) return <p className="error">{job.error.message}</p>
  const j = job.data
  const s = score.data

  const metaParts = [
    j.remote_type && j.remote_type !== 'unknown' ? REMOTE_LABELS[j.remote_type] ?? j.remote_type : null,
    j.seniority,
  ].filter(Boolean)

  return (
    <>
      <p className="small" style={{ margin: '0 0 0.75rem' }}>
        <Link to="/jobs">‹ İlanlara dön</Link>
      </p>
      <PageHeader
        title={j.title ?? 'İlan'}
        subtitle={
          <span className="meta">
            {j.company && <span><IconBuilding size={15} />{j.company}</span>}
            {j.location && <span><IconMapPin size={15} />{j.location}</span>}
            {metaParts.length > 0 && <span>{metaParts.join(' · ')}</span>}
            {(j.sources ?? []).map((x) => <span key={x} className="src">{SOURCE_LABELS[x] ?? x}</span>)}
          </span>
        }
        actions={
          <>
            <button type="button" className="danger" onClick={() => remove.mutate()}>
              <IconTrash size={16} />
              Sil
            </button>
            <button type="button" onClick={() => apply.mutate()} disabled={apply.isPending}>
              <IconCheck size={16} />
              Başvurdum olarak işaretle
            </button>
          </>
        }
      />
      {apply.error && <p className="error">{apply.error.message}</p>}

      <div className="detail-grid">
        <div>
          <section className="panel">
            <div className="panel-head">
              <div>
                <h2>Belgeler</h2>
                <p className="muted small">İlana özel CV, ön yazı ve mail taslağı. Üretim yalnızca butona basınca yapılır.</p>
              </div>
              <select value={language} onChange={(e) => setLanguage(e.target.value as 'tr' | 'en')} style={{ width: 'auto', margin: 0 }}>
                <option value="tr">Türkçe</option>
                <option value="en">İngilizce</option>
              </select>
            </div>
            <div className="row">
              {(Object.keys(DOC_LABELS) as (keyof typeof DOC_LABELS)[]).map((k) => (
                <button key={k} type="button" className="secondary" disabled={generate.isPending} onClick={() => generate.mutate(k)}>
                  <IconFile size={16} />
                  {DOC_LABELS[k]} üret
                </button>
              ))}
            </div>
            {generate.error && <p className="error">{generate.error.message}</p>}
            {notice && !['score_match', 'parse_job'].includes(notice.task) && <p className="ok">{notice.text}</p>}
            {docTasks.map((t) => (
              <LlmTaskPanel key={t.id} task={t} scrollIntoView={t.id === focusTaskId} onDone={taskDone} />
            ))}
            {docs.data?.map((d, i) => <DocumentView key={d.id} doc={d} open={i === 0} />)}
          </section>

          <section className="panel">
            <div className="panel-head">
              <h2>İlan metni</h2>
              {j.urls.map((u) => (
                <a key={u} href={u} target="_blank" rel="noreferrer noopener" className="row small" style={{ gap: '0.3rem' }}>
                  İlanı aç <IconExternal size={14} />
                </a>
              ))}
            </div>
            {(j.required_skills.length > 0 || j.preferred_skills.length > 0) && (
              <div style={{ marginBottom: '0.75rem' }}>
                {j.required_skills.map((x) => <span key={x} className="chip">{x}</span>)}
                {j.preferred_skills.map((x) => <span key={x} className="chip" style={{ opacity: 0.75 }}>{x} (tercih)</span>)}
              </div>
            )}
            {/* Güvenilmeyen veri: yalnızca düz metin olarak gösterilir */}
            <pre className="jobtext">{j.raw_text}</pre>
          </section>
        </div>

        <aside className="sticky">
          <section className="panel">
            <div className="panel-head" style={{ marginBottom: '0.5rem' }}>
              <h2>Uyum skoru</h2>
              <button type="button" className={s ? 'secondary' : undefined} disabled={!(j.parsed_at || j.title) || scoreIt.isPending} onClick={() => scoreIt.mutate()}>
                <IconTarget size={16} />
                {s ? 'Yeniden puanla' : 'Puanla'}
              </button>
            </div>
            {scoreIt.error && <p className="error">{scoreIt.error.message}</p>}
            {notice && ['score_match', 'parse_job'].includes(notice.task) && <p className="ok">{notice.text}</p>}
            {scoreTask && (
              <LlmTaskPanel
                key={scoreTask.id}
                task={scoreTask}
                scrollIntoView={scoreTask.id === focusTaskId}
                onDone={taskDone}
              />
            )}
            {s ? (
              <ScoreView score={s} />
            ) : (
              <EmptyState icon={<IconTarget />} title="Henüz puanlanmadı">
                {j.parsed_at || j.title ? 'Profiline göre gerekçeli bir skor için “Puanla”ya bas.' : 'Önce ilanın ayrıştırılması gerekiyor.'}
              </EmptyState>
            )}
          </section>
        </aside>
      </div>
    </>
  )
}

function ScoreView({ score }: { score: Schemas['ScoreOut'] }) {
  const total = score.total_score ?? 0
  const color = total >= 70 ? 'var(--success)' : total >= 50 ? '#d97706' : '#64748b'
  return (
    <div>
      <div className="score-head">
        <div className="ring" style={{ '--v': total, '--c': color } as CSSProperties}>
          <span>
            <span style={{ textAlign: 'center' }}>
              {score.total_score ?? '–'}
              <small>/ 100</small>
            </span>
          </span>
        </div>
        <div>
          {score.verdict && <span className={`badge ${score.verdict}`}>{VERDICT_LABELS[score.verdict]}</span>}
          <p className="small" style={{ margin: '0.4rem 0 0', color: 'var(--ink-2)' }}>{score.reasoning}</p>
        </div>
      </div>
      <ul className="bars">
        {Object.entries(SCORE_LABELS).map(([k, [label, max]]) => (
          <li key={k}>
            <span>{label}</span>
            <span className="bar">
              <span style={{ width: `${Math.round(((score.scores[k] ?? 0) / max) * 100)}%` }} />
            </span>
            <span>{score.scores[k] ?? '–'}/{max}</span>
          </li>
        ))}
      </ul>
      {score.matched_skills.length > 0 && (
        <div style={{ marginTop: '0.75rem' }}>
          <div className="muted small" style={{ marginBottom: '0.3rem' }}>Eşleşen beceriler</div>
          {score.matched_skills.map((x) => <span key={x} className="chip ok"><IconCheck size={12} />{x}</span>)}
        </div>
      )}
      {score.missing_skills.length > 0 && (
        <div style={{ marginTop: '0.5rem' }}>
          <div className="muted small" style={{ marginBottom: '0.3rem' }}>Eksik beceriler</div>
          {score.missing_skills.map((x) => <span key={x} className="chip miss"><IconX size={12} />{x}</span>)}
        </div>
      )}
      {score.blockers.length > 0 && <p className="error">Engeller: {score.blockers.join('; ')}</p>}
    </div>
  )
}

const TASK_DONE: Record<string, string> = {
  parse_job: 'İlan ayrıştırıldı; artık puanlayabilirsin',
  score_match: 'Uyum skoru kaydedildi',
  generate_cv: 'CV üretildi',
  generate_cover_letter: 'Ön yazı üretildi',
  generate_email: 'Mail taslağı üretildi',
}

type Sourced = { text: string }
type CvContent = {
  headline: Sourced
  summary: Sourced
  experience: { title: string; organization: string; start: string | null; end: string | null; bullets: Sourced[] }[]
  skills: { name: string }[]
  education: { text: string }[]
}

function DocumentView({ doc, open = false }: { doc: Schemas['DocumentOut']; open?: boolean }) {
  const c = (doc.edited_content ?? doc.content) as Record<string, unknown>
  const [copied, setCopied] = useState(false)
  const [printing, setPrinting] = useState(false)
  const stopPrint = useCallback(() => setPrinting(false), [])
  const printName = `${PRINT_NAMES[doc.kind]}_${doc.language.toUpperCase()}`
  const download = useMutation({
    mutationFn: async () => {
      const r = await api.GET('/documents/{doc_id}/download', {
        params: { path: { doc_id: doc.id }, query: { format: 'docx' } },
        parseAs: 'blob',
      })
      if (r.error !== undefined || !r.data) throw new Error('İndirilemedi')
      // Dosya adı sunucudan (Content-Disposition); yoksa basit bir ad
      const cd = r.response.headers.get('Content-Disposition') ?? ''
      const name = /filename="([^"]+)"/.exec(cd)?.[1] ?? `${doc.kind}.docx`
      const url = URL.createObjectURL(r.data as Blob)
      const a = document.createElement('a')
      a.href = url
      a.download = name
      a.click()
      URL.revokeObjectURL(url)
    },
  })
  let text: string
  if (doc.kind === 'cv') {
    const cv = c as unknown as CvContent
    text = [
      cv.headline.text,
      '',
      cv.summary.text,
      '',
      ...cv.experience.flatMap((e) => [
        `${e.title} — ${e.organization} (${e.start ?? '?'} – ${e.end ?? 'halen'})`,
        ...e.bullets.map((b) => `• ${b.text}`),
        '',
      ]),
      `Beceriler: ${cv.skills.map((s) => s.name).join(', ')}`,
      ...cv.education.map((e) => e.text),
    ].join('\n')
  } else if (doc.kind === 'email') {
    text = `Konu: ${String(c.subject)}\n${c.suggested_recipient ? `Alıcı: ${String(c.suggested_recipient)}\n` : ''}\n${String(c.body)}`
  } else {
    text = String(c.body)
  }
  return (
    <details className="doc" open={open}>
      <summary>
        {DOC_LABELS[doc.kind]} ({doc.language.toUpperCase()}) · {new Date(doc.created_at).toLocaleString('tr-TR')}
      </summary>
      <pre>{text}</pre>
      <div className="row">
        <button
          type="button"
          onClick={async () => {
            await navigator.clipboard.writeText(text)
            setCopied(true)
          }}
        >
          {copied ? 'Kopyalandı ✓' : 'Kopyala'}
        </button>
        <button type="button" className="secondary" disabled={download.isPending} onClick={() => download.mutate()}>
          {download.isPending ? 'Hazırlanıyor…' : 'Word olarak indir'}
        </button>
        <button type="button" className="secondary" onClick={() => setPrinting(true)}>
          Yazdır / PDF
        </button>
      </div>
      {download.error && <p className="error">{download.error.message}</p>}
      {printing && <DocumentPrint doc={doc} onDone={stopPrint} fileName={printName} />}
    </details>
  )
}
