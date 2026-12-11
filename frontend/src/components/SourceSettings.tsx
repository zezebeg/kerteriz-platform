import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, unwrap, type Schemas } from '../api/client'

type Source = Schemas['SourceOut']

/** Profil → Kaynaklar: "Şimdi tara"nın hangi kaynaklara bakacağı. */
export function SourceSettings() {
  const sources = useQuery({
    queryKey: ['sources'],
    queryFn: async () => unwrap(await api.GET('/sources')),
  })
  return (
    <section className="panel">
      <h2>Kaynaklar</h2>
      <p className="hint">
        İlanlar sayfasındaki "Şimdi tara" yalnızca açık kaynaklara bakar. Arama kelimeleri yukarıdaki
        "Arama sorguları" listesinden gelir (boşsa hedef rollerin).
      </p>
      <SeniorToggle />
      {sources.error && <p className="error">{sources.error.message}</p>}
      {sources.data?.map((s) => <SourceRow key={s.id} source={s} />)}
    </section>
  )
}

function SourceRow({ source }: { source: Source }) {
  const qc = useQueryClient()
  const [enabled, setEnabled] = useState(source.enabled)
  const [slugs, setSlugs] = useState((source.config.company_slugs ?? []).join(', '))
  const [location, setLocation] = useState(source.config.location ?? '')
  const save = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.PUT('/sources/{source_id}', {
          params: { path: { source_id: source.id } },
          body: {
            enabled,
            config: {
              company_slugs: slugs
                .split(',')
                .map((x) => x.trim())
                .filter(Boolean),
              location: location.trim(),
            },
          },
        }),
      ),
    onSuccess: (s) => {
      setSlugs((s.config.company_slugs ?? []).join(', '))
      qc.setQueryData<Source[]>(['sources'], (old) => old?.map((x) => (x.id === s.id ? s : x)))
    },
  })

  return (
    <div className={`source-row${enabled ? ' on' : ''}`}>
      <label className="row">
        <input
          type="checkbox"
          checked={enabled}
          disabled={!source.available}
          onChange={(e) => setEnabled(e.target.checked)}
        />
        <strong>{source.display_name}</strong>
        {!source.available && <span className="muted"> — {source.unavailable_reason}</span>}
      </label>
      {source.kind === 'ats' ? (
        <label>
          Şirket kısa adları (virgülle; adresteki ad: {source.help})
          <input
            placeholder="ör. gitlab, datadog"
            value={slugs}
            disabled={!source.available}
            onChange={(e) => setSlugs(e.target.value)}
          />
        </label>
      ) : source.kind === 'feed' ? (
        <p className="muted">{source.help}</p>
      ) : (
        <label>
          Konum (boş = her yer)
          <input
            placeholder="ör. Istanbul"
            value={location}
            disabled={!source.available}
            onChange={(e) => setLocation(e.target.value)}
          />
        </label>
      )}
      <button type="button" className="secondary" disabled={!source.available || save.isPending} onClick={() => save.mutate()}>
        Kaydet
      </button>
      {save.isSuccess && <span className="ok"> Kaydedildi</span>}
      {save.error && <p className="error">{save.error.message}</p>}
    </div>
  )
}

/** "Kıdemli ilanları alma": profildeki kesin kriterlerde saklanır; ayar yoksa açık sayılır. */
function SeniorToggle() {
  const qc = useQueryClient()
  const profile = useQuery({
    queryKey: ['profile'],
    queryFn: async () => unwrap(await api.GET('/profile')),
  })
  const hc = (profile.data?.hard_constraints ?? {}) as Record<string, unknown>
  const on = hc.exclude_senior !== false
  const save = useMutation({
    mutationFn: async (value: boolean) =>
      unwrap(await api.PATCH('/profile', { body: { hard_constraints: { ...hc, exclude_senior: value } } })),
    onSuccess: (p) => qc.setQueryData(['profile'], p),
  })
  return (
    <div className={`source-row${on ? ' on' : ''}`}>
      <label className="row">
        <input
          type="checkbox"
          checked={on}
          disabled={!profile.data || save.isPending}
          onChange={(e) => save.mutate(e.target.checked)}
        />
        <strong>Kıdemli ilanları alma</strong>
        <span className="muted">(başlıkta Senior, Sr., Staff, Principal, Lead, Head of, Director, Manager, Kıdemli…)</span>
      </label>
      {save.error && <p className="error">{save.error.message}</p>}
    </div>
  )
}
