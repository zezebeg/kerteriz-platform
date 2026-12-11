import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api, unwrap, type Schemas } from '../api/client'

type Task = Schemas['TaskOut']

const TASK_LABELS: Record<string, string> = {
  parse_cv: 'CV ayrıştırma',
  parse_job: 'İlan ayrıştırma',
  score_match: 'Uyum skoru',
  generate_cv: 'CV üretimi',
  generate_cover_letter: 'Ön yazı',
  generate_email: 'Mail taslağı',
  expand_queries: 'Sorgu önerisi',
}

const LONG_PROMPT = 150_000

/**
 * Manuel sağlayıcı: istemi kopyala → istediğin sohbet aracına yapıştır → cevabı buraya yapıştır.
 * Cevap şemaya uymazsa sorunlar gösterilir; düzeltilip tekrar gönderilebilir.
 */
export function LlmTaskPanel({
  task: initial,
  onDone,
  scrollIntoView = false,
}: {
  task: Task
  onDone?: (t: Task) => void
  /** Yeni açılan görevde paneli görünür alana kaydır (buton sayfanın altında kalabiliyor). */
  scrollIntoView?: boolean
}) {
  const qc = useQueryClient()
  const ref = useRef<HTMLElement>(null)
  useEffect(() => {
    if (scrollIntoView) ref.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }, [scrollIntoView])
  // Parça parça görevde (çok ilanlı puanlama) cevaptan sonra görev yeni istemle açık kalır
  const [latest, setTask] = useState<Task | null>(null)
  const task = latest?.id === initial.id ? latest : initial
  const [raw, setRaw] = useState('')
  const [copied, setCopied] = useState(false)
  const submit = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST('/llm-tasks/{task_id}/response', {
          params: { path: { task_id: task.id } },
          body: { raw },
        }),
      ),
    onSuccess: (t) => {
      void qc.invalidateQueries()
      if (t.status === 'awaiting_response') {
        setTask(t)
        setRaw('')
        setCopied(false)
        return
      }
      onDone?.(t)
    },
  })

  if (task.status === 'completed') {
    return <p className="ok">✓ {TASK_LABELS[task.task] ?? task.task} tamamlandı.</p>
  }

  return (
    <section className="ai-step" ref={ref}>
      <h3>{TASK_LABELS[task.task] ?? task.task}: yapay zekâ adımı</h3>
      {task.progress && task.progress.done > 0 && (
        <p className="ok">
          ✓ {task.progress.done}/{task.progress.total} ilan puanlandı. Kalan {task.progress.total - task.progress.done}{' '}
          ilan için yeni istemi kopyala (aynı sohbete yapıştırabilirsin).
        </p>
      )}
      {task.progress && task.progress.done > 0 && task.error && <p className="muted">Not: {task.error}</p>}
      {(task.prompt?.length ?? 0) > LONG_PROMPT && (
        <p className="error">
          Bu istem çok uzun ({Math.round((task.prompt?.length ?? 0) / 1000)} bin karakter); bazı sohbet araçları kabul
          etmeyebilir. Claude gibi uzun metin kabul eden bir araç kullan ya da daha az ilan seç.
        </p>
      )}
      <ol>
        <li>
          İstemi kopyala ve kullandığın sohbet aracına yapıştır.{' '}
          <button
            type="button"
            onClick={async () => {
              await navigator.clipboard.writeText(task.prompt ?? '')
              setCopied(true)
            }}
          >
            {copied ? 'Kopyalandı ✓' : 'İstemi kopyala'}
          </button>
        </li>
        <li>Gelen cevabın tamamını aşağıya yapıştır ve gönder.</li>
      </ol>
      <details>
        <summary>İstemi göster</summary>
        <pre className="prompt">{task.prompt}</pre>
      </details>
      <textarea
        rows={8}
        value={raw}
        onChange={(e) => setRaw(e.target.value)}
        placeholder="Cevabı buraya yapıştır (JSON)"
      />
      <button type="button" disabled={!raw.trim() || submit.isPending} onClick={() => submit.mutate()}>
        Cevabı gönder
      </button>
      {submit.error && <pre className="error">{submit.error.message}</pre>}
    </section>
  )
}
