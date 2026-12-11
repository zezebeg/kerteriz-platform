// Ortak görünüm parçaları: sayfa başlığı, skor rozeti, benzerlik çubuğu, boş durum.
import type { ReactNode } from 'react'

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="page-header">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="page-subtitle">{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  )
}

/** 0–100 uyum skoru: renk eşiği 70 / 50. */
export function ScorePill({ value }: { value: number | null | undefined }) {
  if (value == null) return <span className="score-pill none">–</span>
  const tone = value >= 70 ? 'high' : value >= 50 ? 'mid' : 'low'
  return <span className={`score-pill ${tone}`}>{value}</span>
}

/** 0–1 benzerlik: yüzde + ince çubuk. */
export function SimilarityBar({ value, title }: { value: number; title?: string }) {
  const pct = Math.max(0, Math.min(100, Math.round(value * 100)))
  return (
    <div className="sim" title={title}>
      <span className="sim-track">
        <span className="sim-fill" style={{ width: `${pct}%` }} />
      </span>
      <span className="sim-value">%{pct}</span>
    </div>
  )
}

export function EmptyState({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      {icon && <div className="empty-icon">{icon}</div>}
      <strong>{title}</strong>
      {children && <p className="muted">{children}</p>}
    </div>
  )
}
