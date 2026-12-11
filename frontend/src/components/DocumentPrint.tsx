import { useEffect, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useQuery } from '@tanstack/react-query'
import { api, unwrap, type Schemas } from '../api/client'

type Doc = Schemas['DocumentOut']

const LABELS = {
  tr: { summary: 'Özet', experience: 'Deneyim', skills: 'Beceriler', education: 'Eğitim', certifications: 'Sertifikalar', languages: 'Diller', projects: 'Projeler', present: 'Halen', subject: 'Konu' },
  en: { summary: 'Summary', experience: 'Experience', skills: 'Skills', education: 'Education', certifications: 'Certifications', languages: 'Languages', projects: 'Projects', present: 'Present', subject: 'Subject' },
} as const

// Düzenlenmiş içerik şemaya uymayabilir: her alan savunmacı okunur (backend docx_export.py ile aynı).
const txt = (v: unknown): string =>
  typeof v === 'string' || typeof v === 'number' ? String(v).trim() : v && typeof v === 'object' && 'text' in v ? txt((v as { text: unknown }).text) : ''
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : [])
const paras = (s: string) => s.split(/\n+/).map((x) => x.trim()).filter(Boolean)

/**
 * "Yazdır / PDF": belgeyi temiz bir sayfa düzeninde yazdırma penceresine verir; kullanıcı
 * "PDF olarak kaydet"i seçer. Ekranda görünmez; yalnızca yazdırırken görünür.
 * Metin düz metin olarak basılır (dangerouslySetInnerHTML yok).
 */
export function DocumentPrint({ doc, onDone, fileName }: { doc: Doc; onDone: () => void; fileName: string }) {
  const profile = useQuery({ queryKey: ['profile'], queryFn: async () => unwrap(await api.GET('/profile')) })
  const ready = !profile.isPending
  useEffect(() => {
    if (!ready) return
    // "PDF olarak kaydet" varsayılan dosya adını sayfa başlığından alır
    const title = document.title
    document.title = fileName
    const done = () => {
      document.title = title
      onDone()
    }
    window.addEventListener('afterprint', done, { once: true })
    const t = window.setTimeout(() => window.print(), 50)
    return () => {
      window.clearTimeout(t)
      window.removeEventListener('afterprint', done)
      document.title = title
    }
  }, [ready, onDone, fileName])

  const c = (doc.edited_content ?? doc.content) as Record<string, unknown>
  const lab = LABELS[doc.language]
  const name = profile.data?.full_name ?? ''
  const contact = profile.data?.contact
  const contactLine = contact
    ? [contact.email, contact.phone, contact.city, contact.linkedin_url, contact.github_url, contact.website_url]
        .filter(Boolean)
        .join(' · ')
    : ''

  let body: ReactNode
  if (doc.kind === 'cv') {
    const experience = arr(c.experience).filter((e): e is Record<string, unknown> => !!e && typeof e === 'object')
    const skills = arr(c.skills).map((s) => txt(s && typeof s === 'object' && 'name' in s ? (s as { name: unknown }).name : s)).filter(Boolean)
    body = (
      <>
        {name && <h1>{name}</h1>}
        {txt(c.headline) && <p><strong>{txt(c.headline)}</strong></p>}
        {contactLine && <p>{contactLine}</p>}
        {txt(c.summary) && (<><h2>{lab.summary}</h2><p>{txt(c.summary)}</p></>)}
        {experience.length > 0 && (
          <>
            <h2>{lab.experience}</h2>
            {experience.map((e, i) => (
              <div key={i}>
                <p>
                  <strong>{[txt(e.title), txt(e.organization)].filter(Boolean).join(' — ')}</strong>
                  {(txt(e.start) || txt(e.end)) && <em> ({txt(e.start) || '?'} – {txt(e.end) || lab.present})</em>}
                </p>
                <ul>{arr(e.bullets).map((b, j) => txt(b) && <li key={j}>{txt(b)}</li>)}</ul>
              </div>
            ))}
          </>
        )}
        {skills.length > 0 && (<><h2>{lab.skills}</h2><p>{skills.join(', ')}</p></>)}
        {(['education', 'certifications', 'languages', 'projects'] as const).map((k) => {
          const items = arr(c[k]).map(txt).filter(Boolean)
          return items.length > 0 && (
            <div key={k}>
              <h2>{lab[k]}</h2>
              <ul>{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </div>
          )
        })}
      </>
    )
  } else if (doc.kind === 'email') {
    body = (
      <>
        <p><strong>{lab.subject}:</strong> {txt(c.subject)}</p>
        {paras(txt(c.body)).map((t, i) => <p key={i}>{t}</p>)}
      </>
    )
  } else {
    const ps = paras(txt(c.body))
    const signed = !!name && ps.length > 0 && ps[ps.length - 1].toLowerCase().includes(name.toLowerCase())
    body = (
      <>
        {name && <h2>{name}</h2>}
        {contactLine && <p>{contactLine}</p>}
        <p className="print-date">{new Date().toLocaleDateString(doc.language === 'tr' ? 'tr-TR' : 'en-US', { day: 'numeric', month: 'long', year: 'numeric' })}</p>
        {ps.map((t, i) => <p key={i}>{t}</p>)}
        {name && !signed && <p>{name}</p>}
      </>
    )
  }
  // Uygulamanın dışına (body'nin doğrudan çocuğu) basılır: yazdırırken uygulama tamamen
  // gizlenir (display: none), boş sayfa kalmaz. thead/tfoot boşlukları her sayfada tekrarlanır;
  // böylece @page kenar boşluğu 0 olabilir ve tarayıcı tarih/adres üst-alt bilgisini basmaz.
  const space = (
    <tr>
      <td>
        <div className="print-space" />
      </td>
    </tr>
  )
  return createPortal(
    <div className="print-area">
      <table className="print-page">
        <thead>{space}</thead>
        <tfoot>{space}</tfoot>
        <tbody>
          <tr>
            <td>{body}</td>
          </tr>
        </tbody>
      </table>
    </div>,
    document.body,
  )
}
