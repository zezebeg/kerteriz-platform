-- Kerteriz seed — yalnızca `supabase db reset` (yerel/CI) sırasında çalışır.
--
-- Bilerek boş: ortak katalog (`public.sources`) migration içinde eklenir, çünkü bulut
-- projesinde de bulunması gerekir ve `db push` seed'i çalıştırmaz.
-- Buraya kullanıcı verisi, test kullanıcısı ya da sır KONMAZ; RLS testleri kendi
-- verisini `supabase/tests/rls_isolation.test.sql` içinde oluşturur.
select 1;
