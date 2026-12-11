// Backend'e tek giriş noktası: OpenAPI'den üretilmiş tiplerle (npm run gen:api).
import createClient, { type Middleware } from 'openapi-fetch'
import { supabase } from '../lib/supabase'
import type { components, paths } from './schema'

export type Schemas = components['schemas']

const authMiddleware: Middleware = {
  async onRequest({ request }) {
    // Kimlik yalnızca Supabase oturum jetonuyla gider; kullanıcı kimliği gövdeye konmaz.
    const { data } = await supabase.auth.getSession()
    const token = data.session?.access_token
    if (token) request.headers.set('Authorization', `Bearer ${token}`)
    return request
  },
}

export const api = createClient<paths>({
  baseUrl: (import.meta.env.VITE_API_URL as string | undefined) ?? 'http://localhost:8000',
})
api.use(authMiddleware)

/** Hata gövdesinden kullanıcıya gösterilecek kısa mesaj. */
export function errorMessage(error: unknown): string {
  if (!error || typeof error !== 'object') return 'Beklenmeyen hata'
  const e = error as { detail?: unknown; problems?: string[] }
  if (e.problems?.length) return e.problems.join('\n')
  const d = e.detail
  if (typeof d === 'string') return d
  if (Array.isArray(d)) return d.map((x: { msg?: string }) => x.msg ?? String(x)).join('\n')
  if (d && typeof d === 'object' && 'message' in d) return String((d as { message: unknown }).message)
  return 'Beklenmeyen hata'
}

/** openapi-fetch sonucunu açar: hata varsa fırlatır (TanStack Query yakalar). */
export function unwrap<T>(res: { data?: T; error?: unknown }): T {
  if (res.error !== undefined) throw new Error(errorMessage(res.error))
  return res.data as T
}
