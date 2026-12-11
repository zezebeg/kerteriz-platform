import { createClient } from '@supabase/supabase-js'

// Yalnızca herkese açık değerler (frontend/.env.local). service_role ASLA burada olmaz.
const url = (import.meta.env.VITE_SUPABASE_URL as string | undefined)?.trim()
const anonKey = (import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined)?.trim()

if (!url || !anonKey || /[<>]/.test(url + anonKey) || !url.startsWith('https://')) {
  throw new Error(
    'frontend/.env.local eksik ya da hâlâ yer tutucu içeriyor. ' +
      'VITE_SUPABASE_URL (https://... ile başlar) ve VITE_SUPABASE_ANON_KEY değerlerini ' +
      'Supabase panelinden doldur, sonra "npm run dev"i yeniden başlat.',
  )
}

export const supabase = createClient(url, anonKey)
