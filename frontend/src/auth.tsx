import type { Session } from '@supabase/supabase-js'
import { useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { supabase } from './lib/supabase'

type AuthState = { session: Session | null | undefined; recovering: boolean; endRecovery: () => void }
const AuthContext = createContext<AuthState>({ session: undefined, recovering: false, endRecovery: () => {} })

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const [session, setSession] = useState<Session | null | undefined>(undefined)
  const [recovering, setRecovering] = useState(false)
  useEffect(() => {
    supabase.auth.getSession().then(({ data }) => setSession(data.session))
    const { data } = supabase.auth.onAuthStateChange((event, s) => {
      // Oturum değişince önbellekteki önceki kullanıcının verisi bir sonraki kullanıcıya görünmesin.
      if (event === 'SIGNED_OUT' || event === 'SIGNED_IN') qc.clear()
      if (event === 'PASSWORD_RECOVERY') setRecovering(true)
      setSession(s)
    })
    return () => data.subscription.unsubscribe()
  }, [qc])
  return (
    <AuthContext.Provider value={{ session, recovering, endRecovery: () => setRecovering(false) }}>
      {children}
    </AuthContext.Provider>
  )
}

/** undefined = yükleniyor, null = giriş yok */
export function useSession() {
  return useContext(AuthContext).session
}

export function useRecovery() {
  const { recovering, endRecovery } = useContext(AuthContext)
  return { recovering, endRecovery }
}

/** Sunucuya ulaşılamasa ya da oturum zaten düşmüş olsa bile yerelde çıkış yapılır. */
export async function signOut() {
  const { error } = await supabase.auth.signOut()
  if (error) await supabase.auth.signOut({ scope: 'local' })
}
