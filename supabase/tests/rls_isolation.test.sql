-- RLS izolasyon testleri. İki kullanıcı (A, B) oluşturur; A'nın B'nin verisini
-- göremediğini ve kendi verisine B'nin kaydını bağlayamadığını doğrular.
-- Herhangi bir doğrulama başarısız olursa EXCEPTION fırlatır (CI kırmızı yanar).
\set ON_ERROR_STOP on

insert into auth.users (id, email) values
  ('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa', 'a@test'),
  ('bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb', 'b@test');

-- Tetikleyici profil + ayar satırlarını oluşturdu mu?
do $$ begin
  if (select count(*) from public.profiles) <> 2 then raise exception 'profil oluşmadı'; end if;
  if (select count(*) from public.user_settings) <> 2 then raise exception 'ayar oluşmadı'; end if;
end $$;

-- B'ye ait bir ilan (servis tarafında)
insert into public.jobs (id, user_id, fingerprint, title)
values ('b0000000-0000-0000-0000-000000000001', 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb', 'fp-b', 'B ilanı');

-- ---- A olarak bağlan ----
-- Backend'in kullanacağı yöntemin aynısı: rol + JSON talepler
set role authenticated;
select set_config('request.jwt.claims',
  '{"sub":"aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa","role":"authenticated"}', false);

do $$ begin
  if (select count(*) from public.jobs) <> 0 then raise exception 'A, B''nin ilanını görüyor'; end if;
  if (select count(*) from public.profiles) <> 1 then raise exception 'A başka profilleri görüyor'; end if;
  if (select count(*) from public.sources) < 1 then raise exception 'katalog okunamıyor'; end if;
end $$;

-- A kendi ilanını ekleyebilmeli
insert into public.jobs (id, user_id, fingerprint, title)
values ('a0000000-0000-0000-0000-000000000001', 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa', 'fp-a', 'A ilanı');

-- A, B adına satır ekleyememeli (RLS with check)
do $$ begin
  begin
    insert into public.jobs (user_id, fingerprint) values ('bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb', 'x');
    raise exception 'A, B adına ilan ekleyebildi';
  exception when insufficient_privilege then null;
  end;
end $$;

-- A, kendi landmark'ına B'nin ilanını bağlayamamalı (bileşik FK)
do $$ begin
  begin
    insert into public.landmarks (user_id, job_id)
    values ('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa', 'b0000000-0000-0000-0000-000000000001');
    raise exception 'kiracılar arası landmark bağlandı';
  exception when foreign_key_violation then null;
  end;
end $$;

-- Başvuru akışı: kaydet → başvur → mülakat; geçmiş ve hatırlatıcılar
insert into public.applications (user_id, job_id)
values ('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa', 'a0000000-0000-0000-0000-000000000001');
update public.applications set status = 'applied';
update public.applications set status = 'interview';

do $$ begin
  if (select count(*) from public.application_status_history) <> 3 then
    raise exception 'durum geçmişi eksik: %', (select count(*) from public.application_status_history);
  end if;
  if (select count(*) from public.reminders where status = 'pending') <> 1 then
    raise exception 'bekleyen hatırlatıcı sayısı yanlış';
  end if;
  if (select reason from public.reminders where status = 'pending') <> 'interview' then
    raise exception 'hatırlatıcı yanlış duruma ait';
  end if;
  if (select applied_at from public.applications) is null then
    raise exception 'applied_at dolmadı';
  end if;
end $$;

-- Durum geçmişine doğrudan yazılamamalı
do $$ begin
  begin
    insert into public.application_status_history (user_id, application_id, to_status)
    select user_id, id, 'offer' from public.applications;
    raise exception 'durum geçmişine doğrudan yazılabildi';
  exception when insufficient_privilege then null;
  end;
end $$;

-- Denetim kaydı güncellenememeli
insert into public.audit_log (user_id, actor, action)
values ('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa', 'user', 'test');
do $$ begin
  begin
    update public.audit_log set action = 'degisti';
    raise exception 'denetim kaydı güncellenebildi';
  exception when insufficient_privilege then null;
  end;
end $$;

-- Storage: A, B'nin klasörüne dosya koyamamalı
do $$ begin
  begin
    insert into storage.objects (bucket_id, name)
    values ('cv-files', 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb/cv.bin');
    raise exception 'A, B''nin klasörüne yazabildi';
  exception when insufficient_privilege then null;
  end;
end $$;
insert into storage.objects (bucket_id, name)
values ('cv-files', 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa/cv.bin');

-- Skor: bileşenler toplanıyor mu, landmark görünümü çalışıyor mu
insert into public.match_scores (user_id, job_id, score_required_skills, score_role,
  score_seniority, score_preferred_skills, score_location, score_language, verdict)
values ('aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa', 'a0000000-0000-0000-0000-000000000001',
  30, 15, 10, 5, 10, 5, 'recommend');
do $$ begin
  if (select total_score from public.latest_match_scores) <> 75 then
    raise exception 'toplam skor yanlış';
  end if;
end $$;

-- ---- anon: hiçbir şey görmemeli ----
reset role;
set role anon;
do $$ begin
  begin
    perform 1 from public.jobs;
    raise exception 'anon ilan tablosunu okuyabildi';
  exception when insufficient_privilege then null;
  end;
end $$;
reset role;

select 'TUM RLS TESTLERI GECTI' as sonuc;
