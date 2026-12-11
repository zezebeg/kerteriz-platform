-- =====================================================================
-- Kerteriz — başlangıç şeması (tek migration)
--
-- Bu şema Sürüm 1 ve Sürüm 2'yi birlikte kapsar. Sürüm 2 için ayrı
-- migration yazılmaz. Sürüm 1'de kullanılmayan tablolar (scan_runs,
-- search_queries, access_events, user_source_settings) boş durur ve
-- Sürüm 1 kodu onlara bağımlı değildir.
--
-- Güvenlik ilkeleri:
--   * Kullanıcı verisi tutan her tabloda user_id + RLS sahiplik politikası.
--   * İlişkiler (user_id, id) bileşik FK ile kurulur: kiracılar arası
--     referans veritabanı seviyesinde imkânsızdır.
--   * Ortak katalog (sources) kullanıcılara yalnızca okunur.
--   * Procrastinate tabloları bu dosyada DEĞİL; kendi aracıyla kurulur
--     (`procrastinate schema --apply`).
-- =====================================================================

create extension if not exists vector with schema extensions;

-- ---------------------------------------------------------------------
-- Enum tipleri
-- ---------------------------------------------------------------------
create type public.lang_code as enum ('tr', 'en');

create type public.remote_type as enum ('onsite', 'hybrid', 'remote', 'unknown');

create type public.source_kind as enum (
  'manual',      -- kullanıcı link/metin yapıştırdı (S1)
  'assistant',   -- tarayıcı eklentisi, kullanıcının açtığı sayfa (ileride)
  'api',         -- Jooble, Greenhouse, Lever, Ashby (S2)
  'supervised'   -- gözetimli gezinti, kullanıcı başlatır (S2)
);

create type public.profile_item_kind as enum (
  'experience', 'education', 'skill', 'certification', 'language', 'project'
);

create type public.verdict as enum ('recommend', 'review', 'skip');

create type public.application_status as enum (
  'saved', 'applied', 'interview', 'offer', 'rejected', 'no_response', 'withdrawn'
);

create type public.reminder_status as enum ('pending', 'done', 'dismissed');

create type public.document_kind as enum ('cv', 'cover_letter', 'email');

create type public.llm_task_type as enum (
  'parse_job', 'score_match', 'generate_cv', 'generate_cover_letter', 'generate_email',
  'parse_cv', 'expand_queries', 'translate_profile'
);

create type public.llm_provider as enum ('manual', 'bridge', 'api');

create type public.llm_task_status as enum (
  'pending',            -- oluşturuldu, istem henüz kopyalanmadı
  'awaiting_response',  -- istem kopyalandı, cevap bekleniyor
  'completed',
  'failed',
  'cancelled'
);

create type public.feedback_kind as enum (
  'not_interested', 'applied', 'review_opened', 'landmark_added', 'landmark_removed'
);

create type public.scan_status as enum ('running', 'paused', 'completed', 'failed', 'cancelled');

create type public.access_event_type as enum (
  'verification_requested',  -- site kullanıcı doğrulaması istedi
  'rate_limited',            -- HTTP 429 veya eşdeğeri
  'access_denied',           -- engelleme / erişim reddi sayfası
  'session_lost',            -- oturum düştü / yeniden giriş istendi
  'account_notice',          -- hesapla ilgili uyarı
  'unexpected_page',         -- beklenmeyen sayfa yapısı
  'other'
);

create type public.access_event_response as enum (
  'slowed_down', 'session_shortened', 'source_paused', 'user_called', 'none'
);

-- ---------------------------------------------------------------------
-- Yardımcı: updated_at
-- ---------------------------------------------------------------------
create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

-- ---------------------------------------------------------------------
-- Kullanıcı ayarları (eşikler, ağırlıklar, hatırlatıcı süreleri)
-- ---------------------------------------------------------------------
create table public.user_settings (
  user_id                  uuid primary key references auth.users (id) on delete cascade,
  threshold_recommend      smallint not null default 70 check (threshold_recommend between 0 and 100),
  threshold_review         smallint not null default 50 check (threshold_review between 0 and 100),
  weight_profile           real not null default 0.5 check (weight_profile between 0 and 1),
  weight_landmark          real not null default 0.5 check (weight_landmark between 0 and 1),
  llm_top_n                smallint not null default 15 check (llm_top_n between 1 and 100),
  exploration_ratio        real not null default 0.12 check (exploration_ratio between 0 and 0.5),
  reminder_days_applied    smallint not null default 10 check (reminder_days_applied > 0),
  reminder_days_interview  smallint not null default 5 check (reminder_days_interview > 0),
  active_llm_provider      public.llm_provider not null default 'manual',
  ui_language              public.lang_code not null default 'tr',
  created_at               timestamptz not null default now(),
  updated_at               timestamptz not null default now(),
  check (threshold_review <= threshold_recommend),
  check (abs(weight_profile + weight_landmark - 1.0) < 0.001)
);

-- ---------------------------------------------------------------------
-- Profil (kullanıcı başına tek kayıt)
-- ---------------------------------------------------------------------
create table public.profiles (
  user_id            uuid primary key references auth.users (id) on delete cascade,
  full_name          text,
  headline_tr        text,
  headline_en        text,
  summary_tr         text,
  summary_en         text,
  -- İletişim bilgileri uygulama tarafında şifreli (envelope encryption)
  contact_ciphertext bytea,
  contact_nonce      bytea,
  wrapped_dek        bytea,          -- ana anahtarla şifrelenmiş kullanıcı veri anahtarı
  dek_version        smallint,
  target_roles       text[] not null default '{}',
  target_locations   text[] not null default '{}',
  remote_preference  public.remote_type not null default 'unknown',
  -- Kullanıcının "kesin" kriterleri (ör. {"excluded_cities": [...]}); tek sert filtre kaynağı
  hard_constraints   jsonb not null default '{}'::jsonb,
  embedding          extensions.vector(384),
  embedding_model    text,
  embedded_at        timestamptz,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now()
);

-- Profil öğeleri: deneyim, eğitim, beceri, sertifika, dil, proje.
-- generate_cv'nin source_map'i bu tablonun id'lerine işaret eder.
create table public.profile_items (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null references auth.users (id) on delete cascade,
  kind        public.profile_item_kind not null,
  -- dilden bağımsız alanlar (tarihler, kurum, beceri adı, seviye...)
  data        jsonb not null default '{}'::jsonb,
  -- dile bağlı metinler
  text_tr     text,
  text_en     text,
  skills      text[] not null default '{}',
  start_date  date,
  end_date    date,
  sort_order  integer not null default 0,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  unique (user_id, id),
  check (end_date is null or start_date is null or end_date >= start_date)
);

-- Yüklenen CV dosyaları (dosyanın kendisi Storage'da, şifreli)
create table public.cv_uploads (
  id                 uuid primary key default gen_random_uuid(),
  user_id            uuid not null references auth.users (id) on delete cascade,
  storage_path       text not null,   -- '<user_id>/<uuid>.bin'
  original_filename  text not null,
  mime_type          text,
  size_bytes         integer check (size_bytes >= 0),
  parsed_at          timestamptz,
  created_at         timestamptz not null default now(),
  unique (user_id, id),
  unique (storage_path)
);

-- ---------------------------------------------------------------------
-- Kaynak kataloğu (ortak, yalnızca okunur)
-- ---------------------------------------------------------------------
create table public.sources (
  id            text primary key,
  kind          public.source_kind not null,
  display_name  text not null,
  is_available  boolean not null default true
);

insert into public.sources (id, kind, display_name) values
  ('manual',      'manual',     'Manuel ekleme'),
  ('assistant',   'assistant',  'Asistan modu'),
  ('jooble',      'api',        'Jooble'),
  ('greenhouse',  'api',        'Greenhouse'),
  ('lever',       'api',        'Lever'),
  ('ashby',       'api',        'Ashby');

-- Kullanıcıya özel kaynak ayarları (S2): açık/kapalı, ATS şirket listesi, oturum bütçesi
create table public.user_source_settings (
  user_id        uuid not null references auth.users (id) on delete cascade,
  source_id      text not null references public.sources (id),
  enabled        boolean not null default false,
  -- ör. {"company_slugs": ["gitlab", "datadog"]} ya da {"country": "tr"}
  config         jsonb not null default '{}'::jsonb,
  -- ör. {"max_pages_per_session": 40, "min_delay_ms": 2000}
  session_budget jsonb not null default '{}'::jsonb,
  paused_until   timestamptz,
  updated_at     timestamptz not null default now(),
  primary key (user_id, source_id)
);

-- ---------------------------------------------------------------------
-- İlanlar (kullanıcı başına; aynı ilan farklı kaynaklardan tek kayıtta)
-- ---------------------------------------------------------------------
create table public.jobs (
  id                    uuid primary key default gen_random_uuid(),
  user_id               uuid not null references auth.users (id) on delete cascade,
  -- normalize(company + title + location) özeti; tekrar ayıklama anahtarı
  fingerprint           text not null,
  title                 text,
  company               text,
  location              text,
  remote_type           public.remote_type not null default 'unknown',
  seniority             text,
  required_skills       text[] not null default '{}',
  preferred_skills      text[] not null default '{}',
  min_experience_years  numeric(4,1) check (min_experience_years >= 0),
  language              public.lang_code,
  apply_email           text,
  -- ilan metni GÜVENİLMEYEN veridir
  raw_text              text,
  description_snippet   text,         -- S2 kart toplamada gelen kısa özet
  parsed_at             timestamptz,  -- parse_job tamamlandığında dolar
  posted_at             timestamptz,
  first_seen_at         timestamptz not null default now(),
  last_seen_at          timestamptz not null default now(),
  is_active_on_source   boolean not null default true,
  embedding             extensions.vector(384),
  embedding_model       text,
  embedded_at           timestamptz,
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now(),
  unique (user_id, id),
  unique (user_id, fingerprint)
);

-- Bir ilanın hangi kaynakta, hangi adreste görüldüğü (S1: tek satır 'manual')
create table public.job_sightings (
  id            uuid primary key default gen_random_uuid(),
  user_id       uuid not null,
  job_id        uuid not null,
  source_id     text not null references public.sources (id),
  external_id   text,           -- kaynağın kendi ilan kimliği (varsa)
  url           text,
  scan_run_id   uuid,           -- S2: hangi tarama oturumunda görüldü
  seen_at       timestamptz not null default now(),
  foreign key (user_id, job_id) references public.jobs (user_id, id) on delete cascade
);
create unique index job_sightings_source_external_uq
  on public.job_sightings (user_id, source_id, external_id)
  where external_id is not null;
create unique index job_sightings_source_url_uq
  on public.job_sightings (user_id, source_id, url)
  where url is not null and external_id is null;

-- Landmark: kullanıcının referans olarak işaretlediği ilanlar
create table public.landmarks (
  user_id     uuid not null,
  job_id      uuid not null,
  note        text,
  created_at  timestamptz not null default now(),
  primary key (user_id, job_id),
  foreign key (user_id, job_id) references public.jobs (user_id, id) on delete cascade
);

-- ---------------------------------------------------------------------
-- LLM görev kuyruğu (manuel mod dahil tüm sağlayıcılar)
-- ---------------------------------------------------------------------
create table public.llm_tasks (
  id             uuid primary key default gen_random_uuid(),
  user_id        uuid not null references auth.users (id) on delete cascade,
  task           public.llm_task_type not null,
  provider       public.llm_provider not null,
  status         public.llm_task_status not null default 'pending',
  input          jsonb not null,
  prompt         text,          -- manuel modda kullanıcıya kopyalatılan istem
  response_raw   text,          -- kullanıcının yapıştırdığı / sağlayıcıdan dönen ham metin
  output         jsonb,         -- şemaya göre doğrulanmış çıktı
  error          text,
  model_version  text,
  -- toplu istemde birden fazla ilan olabilir
  job_ids        uuid[] not null default '{}',
  attempts       smallint not null default 0,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  completed_at   timestamptz,
  unique (user_id, id),
  check ((status = 'completed') = (output is not null and completed_at is not null))
);

-- ---------------------------------------------------------------------
-- Uyum skorları (geçmiş tutulur; güncel skor = en son satır)
-- ---------------------------------------------------------------------
create table public.match_scores (
  id                       uuid primary key default gen_random_uuid(),
  user_id                  uuid not null,
  job_id                   uuid not null,
  -- embedding ön sıralaması (LLM'siz, her ilan için)
  profile_similarity       real,
  landmark_similarity      real,
  nearest_landmark_job_id  uuid,
  combined_similarity      real,
  -- LLM değerlendirmesi (yalnızca ilk N ilan için; aksi halde null)
  score_required_skills    smallint check (score_required_skills between 0 and 40),
  score_role               smallint check (score_role between 0 and 20),
  score_seniority          smallint check (score_seniority between 0 and 15),
  score_preferred_skills   smallint check (score_preferred_skills between 0 and 10),
  score_location           smallint check (score_location between 0 and 10),
  score_language           smallint check (score_language between 0 and 5),
  total_score              smallint generated always as (
    score_required_skills + score_role + score_seniority
    + score_preferred_skills + score_location + score_language
  ) stored,
  matched_skills           text[] not null default '{}',
  missing_skills           text[] not null default '{}',
  blockers                 text[] not null default '{}',
  reasoning                text,
  verdict                  public.verdict,
  is_exploration           boolean not null default false,
  llm_task_id              uuid,
  scored_at                timestamptz not null default now(),
  foreign key (user_id, job_id) references public.jobs (user_id, id) on delete cascade,
  foreign key (user_id, nearest_landmark_job_id) references public.jobs (user_id, id) on delete set null (nearest_landmark_job_id),
  foreign key (user_id, llm_task_id) references public.llm_tasks (user_id, id) on delete set null (llm_task_id)
);

-- ---------------------------------------------------------------------
-- Başvurular
-- ---------------------------------------------------------------------
create table public.applications (
  id                 uuid primary key default gen_random_uuid(),
  user_id            uuid not null,
  job_id             uuid not null,
  status             public.application_status not null default 'saved',
  applied_at         timestamptz,
  status_changed_at  timestamptz not null default now(),
  -- başvuru anında ilanın kopyası (ilan yayından kalkabilir)
  job_snapshot       jsonb,
  contact_email      text,
  notes              text,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  unique (user_id, id),
  unique (user_id, job_id),
  foreign key (user_id, job_id) references public.jobs (user_id, id) on delete cascade,
  check (status in ('saved', 'withdrawn') or applied_at is not null)
);

create table public.application_status_history (
  id              uuid primary key default gen_random_uuid(),
  user_id         uuid not null,
  application_id  uuid not null,
  from_status     public.application_status,
  to_status       public.application_status not null,
  changed_at      timestamptz not null default now(),
  foreign key (user_id, application_id) references public.applications (user_id, id) on delete cascade
);

create table public.reminders (
  id              uuid primary key default gen_random_uuid(),
  user_id         uuid not null,
  application_id  uuid not null,
  due_at          timestamptz not null,
  reason          public.application_status not null,  -- hangi durum için kuruldu
  status          public.reminder_status not null default 'pending',
  created_at      timestamptz not null default now(),
  resolved_at     timestamptz,
  foreign key (user_id, application_id) references public.applications (user_id, id) on delete cascade
);

-- ---------------------------------------------------------------------
-- Üretilen belgeler (yalnızca butonla; CV / ön yazı / mail taslağı)
-- ---------------------------------------------------------------------
create table public.generated_documents (
  id              uuid primary key default gen_random_uuid(),
  user_id         uuid not null,
  job_id          uuid not null,
  application_id  uuid,
  kind            public.document_kind not null,
  language        public.lang_code not null,
  content         jsonb not null,           -- sağlayıcının ürettiği, doğrulanmış hali
  edited_content  jsonb,                    -- kullanıcının düzenlediği hali (varsa)
  source_map      jsonb,                    -- CV: madde → profile_items.id
  llm_task_id     uuid,
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  foreign key (user_id, job_id) references public.jobs (user_id, id) on delete cascade,
  foreign key (user_id, application_id) references public.applications (user_id, id) on delete set null (application_id),
  foreign key (user_id, llm_task_id) references public.llm_tasks (user_id, id) on delete set null (llm_task_id),
  check (kind <> 'cv' or source_map is not null)
);

-- ---------------------------------------------------------------------
-- Geri bildirim (kalibrasyon verisi)
-- ---------------------------------------------------------------------
create table public.feedback (
  id                  uuid primary key default gen_random_uuid(),
  user_id             uuid not null,
  job_id              uuid not null,
  kind                public.feedback_kind not null,
  reason              text,
  score_at_decision   smallint,         -- karar anındaki total_score (kalibrasyon için)
  verdict_at_decision public.verdict,
  created_at          timestamptz not null default now(),
  foreign key (user_id, job_id) references public.jobs (user_id, id) on delete cascade
);

-- ---------------------------------------------------------------------
-- Sürüm 2: arama sorguları, tarama oturumları, erişim olayları
-- ---------------------------------------------------------------------
create table public.search_queries (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null references auth.users (id) on delete cascade,
  query       text not null,
  language    public.lang_code not null,
  generated   boolean not null default false,   -- expand_queries ürettiyse true
  enabled     boolean not null default true,
  created_at  timestamptz not null default now(),
  unique (user_id, query, language)
);

create table public.scan_runs (
  id              uuid primary key default gen_random_uuid(),
  user_id         uuid not null references auth.users (id) on delete cascade,
  source_id       text not null references public.sources (id),
  status          public.scan_status not null default 'running',
  queries         text[] not null default '{}',
  pages_visited   integer not null default 0,
  cards_collected integer not null default 0,
  new_jobs        integer not null default 0,
  error           text,
  started_at      timestamptz not null default now(),
  finished_at     timestamptz,
  unique (user_id, id)
);

alter table public.job_sightings
  add foreign key (user_id, scan_run_id) references public.scan_runs (user_id, id) on delete set null (scan_run_id);

create table public.access_events (
  id               uuid primary key default gen_random_uuid(),
  user_id          uuid not null,
  scan_run_id      uuid,
  source_id        text not null references public.sources (id),
  event_type       public.access_event_type not null,
  response         public.access_event_response not null default 'none',
  session_minute   integer check (session_minute >= 0),
  page_number      integer check (page_number >= 0),
  url              text,
  details          jsonb not null default '{}'::jsonb,
  occurred_at      timestamptz not null default now(),
  foreign key (user_id, scan_run_id) references public.scan_runs (user_id, id) on delete set null (scan_run_id),
  foreign key (user_id) references auth.users (id) on delete cascade
);

-- ---------------------------------------------------------------------
-- Denetim kaydı (yalnızca ekleme; güncelleme/silme yok)
-- ---------------------------------------------------------------------
create table public.audit_log (
  id          bigint generated always as identity primary key,
  user_id     uuid references auth.users (id) on delete set null,
  actor       text not null,          -- 'user' | 'worker' | 'system'
  action      text not null,          -- ör. 'cv.download', 'profile.update'
  entity      text,
  entity_id   uuid,
  details     jsonb not null default '{}'::jsonb,
  occurred_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------
-- İndeksler
-- ---------------------------------------------------------------------
create index profile_items_user_kind_idx on public.profile_items (user_id, kind, sort_order);
create index jobs_user_seen_idx on public.jobs (user_id, last_seen_at desc);
create index jobs_embedding_hnsw on public.jobs
  using hnsw (embedding extensions.vector_cosine_ops);
create index job_sightings_job_idx on public.job_sightings (user_id, job_id);
create index match_scores_job_latest_idx on public.match_scores (user_id, job_id, scored_at desc);
create index match_scores_verdict_idx on public.match_scores (user_id, verdict, scored_at desc);
create index llm_tasks_queue_idx on public.llm_tasks (user_id, status, created_at)
  where status in ('pending', 'awaiting_response');
create index applications_status_idx on public.applications (user_id, status);
create index reminders_due_idx on public.reminders (user_id, due_at) where status = 'pending';
create index generated_documents_job_idx on public.generated_documents (user_id, job_id, kind);
create index feedback_user_idx on public.feedback (user_id, created_at desc);
create index scan_runs_user_idx on public.scan_runs (user_id, started_at desc);
create index access_events_source_idx on public.access_events (user_id, source_id, occurred_at desc);
create index audit_log_user_idx on public.audit_log (user_id, occurred_at desc);

-- ---------------------------------------------------------------------
-- Görünümler
-- ---------------------------------------------------------------------
-- Her ilanın en güncel skoru. security_invoker: çağıranın RLS'i uygulanır.
create view public.latest_match_scores
with (security_invoker = true) as
select distinct on (ms.user_id, ms.job_id) ms.*
from public.match_scores ms
order by ms.user_id, ms.job_id, ms.scored_at desc;

-- ---------------------------------------------------------------------
-- Tetikleyiciler
-- ---------------------------------------------------------------------
create trigger user_settings_updated_at before update on public.user_settings
  for each row execute function public.set_updated_at();
create trigger profiles_updated_at before update on public.profiles
  for each row execute function public.set_updated_at();
create trigger profile_items_updated_at before update on public.profile_items
  for each row execute function public.set_updated_at();
create trigger jobs_updated_at before update on public.jobs
  for each row execute function public.set_updated_at();
create trigger llm_tasks_updated_at before update on public.llm_tasks
  for each row execute function public.set_updated_at();
create trigger applications_updated_at before update on public.applications
  for each row execute function public.set_updated_at();
create trigger generated_documents_updated_at before update on public.generated_documents
  for each row execute function public.set_updated_at();
create trigger user_source_settings_updated_at before update on public.user_source_settings
  for each row execute function public.set_updated_at();

-- Yeni kullanıcı: profil + ayar satırı otomatik oluşur
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.profiles (user_id) values (new.id);
  insert into public.user_settings (user_id) values (new.id);
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- Başvuru durumu: geçmiş kaydı + hatırlatıcı yönetimi
create or replace function public.handle_application_status()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if tg_op = 'UPDATE' and new.status is not distinct from old.status then
    return new;
  end if;

  new.status_changed_at := now();
  -- 'saved' dışındaki her ilerleme bir başvuru yapıldığını ima eder
  if new.status not in ('saved', 'withdrawn') and new.applied_at is null then
    new.applied_at := now();
  end if;

  return new;
end;
$$;

create trigger applications_status_before
  before insert or update of status on public.applications
  for each row execute function public.handle_application_status();

-- security definer: durum geçmişi tablosu kullanıcıya yalnızca okunur, yazmayı bu
-- tetikleyici yapar. Yalnızca RLS'ten geçmiş satırın kendi user_id'sini kullanır.
create or replace function public.after_application_status()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  days smallint;
begin
  if tg_op = 'UPDATE' and new.status is not distinct from old.status then
    return null;
  end if;

  insert into public.application_status_history (user_id, application_id, from_status, to_status)
  values (new.user_id, new.id, case when tg_op = 'UPDATE' then old.status end, new.status);

  -- Eski bekleyen hatırlatıcılar kapanır; yeni durum için gerekirse yenisi kurulur
  update public.reminders
     set status = 'dismissed', resolved_at = now()
   where user_id = new.user_id and application_id = new.id and status = 'pending';

  if new.status in ('applied', 'interview') then
    select case new.status
             when 'applied'   then s.reminder_days_applied
             when 'interview' then s.reminder_days_interview
           end
      into days
      from public.user_settings s
     where s.user_id = new.user_id;

    insert into public.reminders (user_id, application_id, due_at, reason)
    values (new.user_id, new.id, now() + make_interval(days => coalesce(days, 10)), new.status);
  end if;

  return null;
end;
$$;

create trigger applications_status_after
  after insert or update of status on public.applications
  for each row execute function public.after_application_status();

-- ---------------------------------------------------------------------
-- Row-Level Security
-- ---------------------------------------------------------------------
alter table public.user_settings              enable row level security;
alter table public.profiles                   enable row level security;
alter table public.profile_items              enable row level security;
alter table public.cv_uploads                 enable row level security;
alter table public.sources                    enable row level security;
alter table public.user_source_settings       enable row level security;
alter table public.jobs                       enable row level security;
alter table public.job_sightings              enable row level security;
alter table public.landmarks                  enable row level security;
alter table public.llm_tasks                  enable row level security;
alter table public.match_scores               enable row level security;
alter table public.applications               enable row level security;
alter table public.application_status_history enable row level security;
alter table public.reminders                  enable row level security;
alter table public.generated_documents        enable row level security;
alter table public.feedback                   enable row level security;
alter table public.search_queries             enable row level security;
alter table public.scan_runs                  enable row level security;
alter table public.access_events              enable row level security;
alter table public.audit_log                  enable row level security;

-- Sahiplik politikası: tüm kullanıcı tablolarına aynı kural
do $$
declare
  t text;
begin
  foreach t in array array[
    'user_settings', 'profiles', 'profile_items', 'cv_uploads', 'user_source_settings',
    'jobs', 'job_sightings', 'landmarks', 'llm_tasks', 'match_scores', 'applications',
    'reminders', 'generated_documents', 'feedback', 'search_queries', 'scan_runs',
    'access_events'
  ] loop
    execute format(
      'create policy %I on public.%I for all to authenticated '
      'using (user_id = (select auth.uid())) '
      'with check (user_id = (select auth.uid()))',
      t || '_owner', t
    );
  end loop;
end;
$$;

-- profiles / user_settings satırları tetikleyiciyle oluşur; silme hesapla birlikte (cascade)
revoke delete on public.profiles, public.user_settings from authenticated;

-- Durum geçmişi: yalnızca okunur (tetikleyici yazar)
create policy application_status_history_read on public.application_status_history
  for select to authenticated using (user_id = (select auth.uid()));

-- Kaynak kataloğu: yalnızca okunur
create policy sources_read on public.sources
  for select to authenticated using (true);

-- Denetim kaydı: kullanıcı kendi kayıtlarını okur ve ekler; güncelleme/silme yok
create policy audit_log_read on public.audit_log
  for select to authenticated using (user_id = (select auth.uid()));
create policy audit_log_insert on public.audit_log
  for insert to authenticated with check (user_id = (select auth.uid()) and actor = 'user');
revoke update, delete on public.audit_log from authenticated;

-- anon rolü hiçbir tabloya erişemez
revoke all on all tables in schema public from anon;

-- ---------------------------------------------------------------------
-- Storage: CV dosyaları (özel bucket, klasör = user_id)
-- ---------------------------------------------------------------------
insert into storage.buckets (id, name, public, file_size_limit)
values ('cv-files', 'cv-files', false, 10485760)
on conflict (id) do nothing;

create policy cv_files_owner_select on storage.objects
  for select to authenticated
  using (bucket_id = 'cv-files' and (storage.foldername(name))[1] = (select auth.uid())::text);

create policy cv_files_owner_insert on storage.objects
  for insert to authenticated
  with check (bucket_id = 'cv-files' and (storage.foldername(name))[1] = (select auth.uid())::text);

create policy cv_files_owner_delete on storage.objects
  for delete to authenticated
  using (bucket_id = 'cv-files' and (storage.foldername(name))[1] = (select auth.uid())::text);
