-- Sürüm 2: ek ücretsiz ve resmi API kaynakları (ortak katalog; kullanıcı verisi yok).
-- Tekrar çalıştırılabilir: var olan satıra dokunmaz.
insert into public.sources (id, kind, display_name) values
  ('careerjet',       'api', 'Careerjet'),
  ('smartrecruiters', 'api', 'SmartRecruiters'),
  ('remotive',        'api', 'Remotive'),
  ('himalayas',       'api', 'Himalayas'),
  ('jobicy',          'api', 'Jobicy'),
  ('remoteok',        'api', 'Remote OK'),
  ('arbeitnow',       'api', 'Arbeitnow')
on conflict (id) do nothing;
