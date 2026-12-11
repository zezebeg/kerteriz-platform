import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, unwrap, type Schemas } from '../api/client'
import { LlmTaskPanel } from './LlmTaskPanel'

type Query = Schemas['QueryOut']

/** Profil → Arama sorguları: "Şimdi tara"nın aradığı kelimeler. Liste boşsa hedef roller kullanılır. */
export function SearchQueries() {
  const qc = useQueryClient()
  const key = ['search-queries']
  const queries = useQuery({ queryKey: key, queryFn: async () => unwrap(await api.GET('/search-queries')) })
  const [text, setText] = useState('')
  const [language, setLanguage] = useState<'tr' | 'en'>('tr')
  const [task, setTask] = useState<Schemas['TaskOut'] | null>(null)
  const refresh = () => void qc.invalidateQueries({ queryKey: key })

  const add = useMutation({
    mutationFn: async () => unwrap(await api.POST('/search-queries', { body: { query: text, language } })),
    onSuccess: () => {
      setText('')
      refresh()
    },
  })
  const toggle = useMutation({
    mutationFn: async (q: Query) =>
      unwrap(
        await api.PATCH('/search-queries/{query_id}', {
          params: { path: { query_id: q.id } },
          body: { enabled: !q.enabled },
        }),
      ),
    onSuccess: refresh,
  })
  const remove = useMutation({
    mutationFn: async (q: Query) => {
      const r = await api.DELETE('/search-queries/{query_id}', { params: { path: { query_id: q.id } } })
      if (r.error !== undefined) throw new Error('Silinemedi')
    },
    onSuccess: refresh,
  })
  const suggest = useMutation({
    mutationFn: async () => unwrap(await api.POST('/search-queries/suggest')),
    onSuccess: setTask,
  })

  const list = queries.data ?? []
  const active = list.filter((q) => q.enabled).length
  return (
    <section className="panel">
      <div className="row spread">
        <h2>Arama sorguları</h2>
        <button type="button" disabled={suggest.isPending || !!task} onClick={() => suggest.mutate()}>
          Yapay zekâ ile öner
        </button>
      </div>
      <p className="hint">
        "Şimdi tara" bu kelimelerle arar (Jooble'da sorgu başına bir arama; Greenhouse/Lever/Ashby'de unvan
        eşleştirmesi). Liste boşsa ya da hepsi kapalıysa hedef rollerin kullanılır.
      </p>
      {suggest.error && <p className="error">{suggest.error.message}</p>}
      {task && (
        <LlmTaskPanel
          task={task}
          scrollIntoView
          onDone={() => {
            setTask(null)
            refresh()
          }}
        />
      )}

      <div className="row">
        <input
          placeholder="ör. Siber Güvenlik Analisti"
          value={text}
          maxLength={80}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && text.trim().length >= 2) add.mutate()
          }}
        />
        <select value={language} onChange={(e) => setLanguage(e.target.value as 'tr' | 'en')}>
          <option value="tr">TR</option>
          <option value="en">EN</option>
        </select>
        <button type="button" disabled={text.trim().length < 2 || add.isPending} onClick={() => add.mutate()}>
          Ekle
        </button>
      </div>
      {add.error && <p className="error">{add.error.message}</p>}

      {list.length > 0 && (
        <p className="muted">
          {active} / {list.length} sorgu açık.
        </p>
      )}
      <ul className="items">
        {list.map((q) => (
          <li key={q.id} className="row">
            <label className="row">
              <input type="checkbox" checked={q.enabled} onChange={() => toggle.mutate(q)} />
              <span className={q.enabled ? '' : 'muted'}>{q.query}</span>
            </label>
            <span className="muted">{q.language.toUpperCase()}</span>
            {q.generated && <span className="badge review">öneri</span>}
            <button type="button" className="link" onClick={() => remove.mutate(q)}>
              Sil
            </button>
          </li>
        ))}
      </ul>
      {(toggle.error || remove.error) && <p className="error">{(toggle.error ?? remove.error)?.message}</p>}
    </section>
  )
}
