import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'
import { api, unwrap, type Schemas } from '../api/client'
import { LlmTaskPanel } from '../components/LlmTaskPanel'
import { IconBriefcase, IconBuilding, IconCompass, IconMapPin, IconRefresh, IconSparkles, IconTarget, IconThumbDown, IconThumbUp } from '../components/Icons'
import { EmptyState, PageHeader, ScorePill, SimilarityBar } from '../components/ui'
import { VERDICT_LABELS } from './Jobs'

type Task = Schemas['TaskOut']
type Feedback = 'up' | 'down' | null

const pct = (x: number | null | undefined) => (x == null ? '–' : `%${Math.round(x * 100)}`)

export function RecommendationsPage() {
  const qc = useQueryClient()
  const [task, setTask] = useState<Task | null>(null)
  const [progress, setProgress] = useState<string | null>(null)

  const rec = useQuery({
    queryKey: ['recommendations'],
    queryFn: async () => unwrap(await api.GET('/recommendations')),
  })

  // Vektörleri parça parça hesapla: sunucu bir çağrıda en çok 100 ilan işler.
  const refresh = useMutation({
    mutationFn: async () => {
      let done = 0
      for (let i = 0; i < 60; i++) {
        setProgress(done === 0 ? 'Anlam modeli hazırlanıyor (ilk sefer model iner, biraz sürebilir)…' : `${done} ilan işlendi…`)
        const r = unwrap(await api.POST('/recommendations/refresh'))
        done += r.embedded
        if (r.remaining === 0) break
      }
      return done
    },
    onSettled: () => {
      setProgress(null)
      void qc.invalidateQueries({ queryKey: ['recommendations'] })
    },
  })

  const feedback = useMutation({
    mutationFn: async ({ id, value }: { id: string; value: Feedback }) =>
      unwrap(await api.PUT('/jobs/{job_id}/feedback', { params: { path: { job_id: id } }, body: { value } })),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['recommendations'] }),
  })

  const items = rec.data?.items ?? []
  const toScore = items.filter((i) => i.title && i.total_score == null).map((i) => i.id)
  const score = useMutation({
    mutationFn: async () => unwrap(await api.POST('/jobs/score', { body: { job_ids: toScore } })),
    onSuccess: setTask,
  })

  const data = rec.data
  return (
    <>
      <PageHeader
        title="Önerilen İlanlar"
        subtitle="Profiline ve beğendiğin referans ilanlara anlamca en yakın ilanlar. Keşif işaretliler biraz farklı ama ilgini çekebilir."
        actions={
          <>
            <button type="button" className="secondary" disabled={toScore.length === 0 || score.isPending || !!task} onClick={() => score.mutate()}>
              <IconTarget size={16} />
              Puanlanmamışları puanla ({toScore.length})
            </button>
            <button type="button" disabled={refresh.isPending} onClick={() => refresh.mutate()}>
              <IconRefresh size={16} />
              Sıralamayı güncelle
            </button>
          </>
        }
      />
      {task && (
        <LlmTaskPanel
          task={task}
          scrollIntoView
          onDone={() => {
            setTask(null)
            void qc.invalidateQueries({ queryKey: ['recommendations'] })
            void qc.invalidateQueries({ queryKey: ['jobs'] })
          }}
        />
      )}

      {data && data.profile_ready && (
        <div className="stats">
          <div className="stat accent">
            <div className="stat-value">{items.length}</div>
            <div className="stat-label">Önerilen ilan</div>
          </div>
          <div className="stat">
            <div className="stat-value">{data.candidates}</div>
            <div className="stat-label">Değerlendirilen aday</div>
          </div>
          <div className="stat">
            <div className="stat-value">{data.landmarks.length}</div>
            <div className="stat-label">Referans ilan</div>
          </div>
          <div className="stat">
            <div className="stat-value">{data.not_embedded}</div>
            <div className="stat-label">Sıralamayı bekleyen</div>
          </div>
        </div>
      )}

      {progress && <p className="ok">{progress}</p>}
      {refresh.error && <p className="error">{refresh.error.message}</p>}
      {score.error && <p className="error">{score.error.message}</p>}
      {rec.error && <p className="error">{rec.error.message}</p>}

      <section className="panel flush">
        {data && !data.profile_ready && (
          <EmptyState icon={<IconSparkles />} title="Henüz sıralama yok">
            Profilini doldurduysan “Sıralamayı güncelle”ye bas.
          </EmptyState>
        )}
        {data && data.profile_ready && data.not_embedded > 0 && (
          <p className="hint" style={{ padding: '0.9rem 1.4rem 0' }}>
            {data.not_embedded} yeni ilan henüz sıralamada yok; “Sıralamayı güncelle”ye bas.
          </p>
        )}

        {items.length > 0 && (
          <div className="table-wrap" style={{ borderTop: data && data.not_embedded > 0 ? undefined : 0 }}>
            <table className="cards">
              <thead>
                <tr>
                  <th>İlan</th><th>Benzerlik</th><th>Skor</th><th>Karar</th><th className="num">Geri bildirim</th>
                </tr>
              </thead>
              <tbody>
                {items.map((j) => (
                  <tr key={j.id}>
                    <td>
                      <div className="row" style={{ gap: '0.4rem' }}>
                        <Link className="job-title" to={`/jobs/${j.id}`}>{j.title ?? '(ayrıştırılmadı)'}</Link>
                        {j.is_exploration && (
                          <span className="badge explore" title="Keşif: biraz farklı ama ilgini çekebilir">
                            <IconCompass size={12} /> Keşif
                          </span>
                        )}
                      </div>
                      <div className="meta small" style={{ marginTop: '0.15rem' }}>
                        {j.company && <span><IconBuilding size={14} />{j.company}</span>}
                        {j.location && <span><IconMapPin size={14} />{j.location}</span>}
                      </div>
                      {j.nearest_landmark_title && (
                        <div className="muted small">En yakın referans: {j.nearest_landmark_title}</div>
                      )}
                      {j.reasoning && <div className="small" style={{ color: 'var(--ink-2)', marginTop: '0.25rem', maxWidth: '44rem' }}>{j.reasoning}</div>}
                    </td>
                    <td data-label="Benzerlik">
                      <SimilarityBar
                        value={j.similarity}
                        title={`Profil ${pct(j.profile_similarity)} · Referans ${pct(j.landmark_similarity)}`}
                      />
                    </td>
                    <td data-label="Skor"><ScorePill value={j.total_score} /></td>
                    <td data-label="Karar">{j.verdict ? <span className={`badge ${j.verdict}`}>{VERDICT_LABELS[j.verdict]}</span> : <span className="muted">–</span>}</td>
                    <td data-label="Geri bildirim" className="num">
                      <div className="row" style={{ justifyContent: 'flex-end', flexWrap: 'nowrap' }}>
                        <button
                          type="button"
                          className="icon up"
                          title="Beğendim: referans ilan yap"
                          aria-label="Beğendim"
                          disabled={feedback.isPending}
                          onClick={() => feedback.mutate({ id: j.id, value: 'up' })}
                        >
                          <IconThumbUp size={16} />
                        </button>
                        <button
                          type="button"
                          className="icon down"
                          title="İlgilenmiyorum"
                          aria-label="İlgilenmiyorum"
                          disabled={feedback.isPending}
                          onClick={() => feedback.mutate({ id: j.id, value: 'down' })}
                        >
                          <IconThumbDown size={16} />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && data.profile_ready && items.length === 0 && (
          <EmptyState icon={<IconBriefcase />} title="Önerilecek ilan yok">
            Önce İlanlar sayfasından tarama yap, sonra sıralamayı güncelle.
          </EmptyState>
        )}
        {data && data.candidates > items.length && items.length > 0 && (
          <div className="table-foot">
            <span className="muted small">{data.candidates} aday içinden en iyi {items.length} ilan gösteriliyor.</span>
          </div>
        )}
      </section>

      {data && data.landmarks.length > 0 && (
        <section className="panel">
          <h2>Referans ilanların</h2>
          <p className="hint">👍 verdiğin ilanlar. Yeni ilanlar bunlara benzerliğe göre de ölçülür.</p>
          <ul className="items">
            {data.landmarks.map((l) => (
              <li key={l.job_id}>
                <IconThumbUp size={15} style={{ color: 'var(--success)' }} />
                <Link className="job-title" to={`/jobs/${l.job_id}`}>{l.title ?? '(ayrıştırılmadı)'}</Link>
                {l.company && <span className="muted small">{l.company}</span>}
                <button
                  type="button"
                  className="link"
                  disabled={feedback.isPending}
                  onClick={() => feedback.mutate({ id: l.job_id, value: null })}
                >
                  Kaldır
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}
