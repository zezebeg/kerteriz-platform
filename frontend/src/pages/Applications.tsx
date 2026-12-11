import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { api, unwrap, type Schemas } from '../api/client'
import { IconBell, IconCheck, IconClipboard } from '../components/Icons'
import { EmptyState, PageHeader } from '../components/ui'

type Status = Schemas['ApplicationSummary']['status']
export const STATUS_LABELS: Record<Status, string> = {
  saved: 'Kaydedildi',
  applied: 'Başvuruldu',
  interview: 'Mülakat',
  offer: 'Teklif',
  rejected: 'Red',
  no_response: 'Yanıt yok',
  withdrawn: 'Geri çekildi',
}

const fmt = (d: string | null | undefined) => (d ? new Date(d).toLocaleDateString('tr-TR') : '–')

export function ApplicationsPage() {
  const qc = useQueryClient()
  const apps = useQuery({ queryKey: ['applications'], queryFn: async () => unwrap(await api.GET('/applications')) })
  const update = useMutation({
    mutationFn: async ({ id, status }: { id: string; status: Status }) =>
      unwrap(await api.PATCH('/applications/{app_id}', { params: { path: { app_id: id } }, body: { status } })),
    onSuccess: () => qc.invalidateQueries(),
  })
  const list = apps.data ?? []
  const by = (st: Status[]) => list.filter((a) => st.includes(a.status)).length
  return (
    <>
      <PageHeader title="Başvurular" subtitle="Başvurduğun ilanlar ve durumları. Durumu değiştirdiğinde hatırlatıcılar buna göre ayarlanır." />
      {update.error && <p className="error">{update.error.message}</p>}

      {list.length > 0 && (
        <div className="stats">
          <div className="stat accent">
            <div className="stat-value">{list.length}</div>
            <div className="stat-label">Toplam</div>
          </div>
          <div className="stat">
            <div className="stat-value">{by(['applied', 'no_response'])}</div>
            <div className="stat-label">Yanıt bekleniyor</div>
          </div>
          <div className="stat">
            <div className="stat-value">{by(['interview'])}</div>
            <div className="stat-label">Mülakat</div>
          </div>
          <div className="stat">
            <div className="stat-value">{by(['offer'])}</div>
            <div className="stat-label">Teklif</div>
          </div>
        </div>
      )}

      <section className="panel flush">
        {list.length > 0 && (
          <div className="table-wrap" style={{ borderTop: 0 }}>
            <table className="cards">
              <thead>
                <tr><th>İlan</th><th>Durum</th><th>Başvuru</th><th>Sonraki hatırlatma</th></tr>
              </thead>
              <tbody>
                {list.map((a) => (
                  <tr key={a.id}>
                    <td>
                      <Link className="job-title" to={`/jobs/${a.job_id}`}>{a.title ?? '(ilan)'}</Link>
                      {a.company && <div className="muted small">{a.company}</div>}
                    </td>
                    <td data-label="Durum">
                      <select
                        aria-label="Durumu değiştir"
                        className={`status-select status ${a.status}`}
                        value={a.status}
                        onChange={(e) => update.mutate({ id: a.id, status: e.target.value as Status })}
                      >
                        {Object.entries(STATUS_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                      </select>
                    </td>
                    <td data-label="Başvuru">{fmt(a.applied_at)}</td>
                    <td data-label="Hatırlatma">{fmt(a.next_reminder_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {apps.data?.length === 0 && (
          <EmptyState icon={<IconClipboard />} title="Henüz başvuru yok">
            Bir ilanın sayfasından “Başvurdum olarak işaretle” ile ekleyebilirsin.
          </EmptyState>
        )}
      </section>
    </>
  )
}

export function RemindersPage() {
  const qc = useQueryClient()
  const due = useQuery({ queryKey: ['reminders', 'due'], queryFn: async () => unwrap(await api.GET('/reminders', { params: { query: { due: true } } })) })
  const resolve = useMutation({
    mutationFn: async ({ id, status }: { id: string; status: 'done' | 'dismissed' }) =>
      unwrap(await api.PATCH('/reminders/{reminder_id}', { params: { path: { reminder_id: id } }, body: { status } })),
    onSuccess: () => qc.invalidateQueries(),
  })
  return (
    <>
      <PageHeader
        title="Hatırlatıcılar"
        subtitle="Zamanı gelmiş, sessiz kalan başvurular. Takip maili için ilan sayfasından “Mail taslağı” üretebilirsin."
      />
      {due.data?.map((r) => (
        <div key={r.id} className="reminder">
          <span className="empty-icon" style={{ margin: 0, background: 'var(--warning-soft)', color: 'var(--warning)' }}>
            <IconBell />
          </span>
          <div className="reminder-body">
            <strong>{r.title ?? '(ilan)'}</strong>
            {r.company && <span className="muted"> · {r.company}</span>}
            <div className="muted small">
              <span className={`status ${r.reason}`}>{STATUS_LABELS[r.reason]}</span> durumunda, {fmt(r.due_at)} itibarıyla ses yok.
            </div>
          </div>
          <div className="row">
            <button type="button" onClick={() => resolve.mutate({ id: r.id, status: 'done' })}>
              <IconCheck size={16} />
              Takip ettim
            </button>
            <button type="button" className="secondary" onClick={() => resolve.mutate({ id: r.id, status: 'dismissed' })}>
              Kapat
            </button>
          </div>
        </div>
      ))}
      {due.data?.length === 0 && (
        <section className="panel">
          <EmptyState icon={<IconCheck />} title="Bekleyen hatırlatıcı yok">
            Her şey yolunda. Sessiz kalan başvurular burada görünecek.
          </EmptyState>
        </section>
      )}
    </>
  )
}
