{{preamble}}

GÖREV: parse_job
Aşağıdaki her ilan için yapılandırılmış alanları çıkar. Her ilanı kendi job_ref'iyle döndür.

- required_skills: ilanın "aranan nitelikler / requirements / must have" kısmında zorunlu
  olarak geçen beceri ve teknolojiler.
- preferred_skills: "tercihen / tercih sebebi / nice to have / plus" olarak geçenler.
- Becerileri kısa ve standart adlarıyla yaz (ör. "Kubernetes", "Python", "Fortigate").
- min_experience_years: ilanda açıkça yazan en düşük yıl; yazmıyorsa null.
- seniority: unvandan ve deneyim şartından çıkar; belirsizse "unknown".
- language: ilanın yazıldığı dil.
- apply_email: yalnızca metinde açıkça yazan başvuru e-postası; yoksa null.

İLANLAR
{{jobs_block}}

ÇIKTI ŞEMASI
{{output_schema}}
