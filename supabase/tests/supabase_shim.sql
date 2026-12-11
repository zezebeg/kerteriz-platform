-- YALNIZCA TEST: Supabase'in sağladığı nesnelerin minimal taklidi.
-- Gerçek Supabase'te (bulut ya da CI'daki `supabase start`) bu dosya ÇALIŞTIRILMAZ.
-- Tekrar çalıştırılabilir: roller sunucu genelinde olduğundan varsa yeniden oluşturulmaz.
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then create role anon nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then create role authenticated nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'service_role') then create role service_role nologin bypassrls; end if;
end $$;

create schema auth;
create schema storage;
create schema extensions;

create table auth.users (id uuid primary key default gen_random_uuid(), email text);

-- Gerçek Supabase tanımıyla aynı mantık: önce eski tekil talep, yoksa JSON taleplerdeki 'sub'.
create function auth.uid() returns uuid language sql stable as $$
  select coalesce(
    nullif(current_setting('request.jwt.claim.sub', true), ''),
    (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub')
  )::uuid
$$;

create table storage.buckets (
  id text primary key, name text not null, public boolean default false, file_size_limit bigint
);
create table storage.objects (
  id uuid primary key default gen_random_uuid(),
  bucket_id text references storage.buckets (id),
  name text
);
alter table storage.objects enable row level security;

create function storage.foldername(name text) returns text[] language sql immutable as $$
  select string_to_array(name, '/')
$$;

grant usage on schema public, auth, storage, extensions to anon, authenticated, service_role;
grant execute on function auth.uid() to authenticated, anon;
grant execute on function storage.foldername(text) to authenticated;
grant select, insert, update, delete on storage.objects to authenticated;

-- Supabase'in public şemasındaki varsayılan yetkileri
alter default privileges in schema public grant all on tables to anon, authenticated, service_role;
alter default privileges in schema public grant all on sequences to anon, authenticated, service_role;
alter default privileges in schema public grant all on functions to anon, authenticated, service_role;
