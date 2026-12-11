{{preamble}}

GÖREV: score_match
Adayın profilini her ilanla karşılaştır ve aşağıdaki ölçeklerle puanla. Toplamı ve
"öner/atla" kararını SEN verme; yalnızca bileşen puanlarını ver.

PUANLAMA ÖLÇEĞİ
- required_skills (0–40): zorunlu becerilerin karşılanma oranı × 40, yuvarla.
  Yakın eşdeğerler yarım sayılır (ör. ilan "Azure" istiyor, adayda "AWS" var).
- role (0–20): 20 = adayın hedef rolüyle aynı iş; 10 = komşu rol; 0 = ilgisiz alan.
- seniority (0–15): 15 = deneyim şartını karşılıyor; her eksik yıl için −4; aday çok
  kıdemliyse (3+ yıl fazla) −5.
- preferred_skills (0–10): tercih sebebi becerilerin karşılanma oranı × 10; ilanda tercih
  sebebi yoksa 10.
- location (0–10): 10 = adayın tercihleriyle uyumlu konum/çalışma şekli; 5 = taşınma ya da
  hibrit uzlaşma gerekiyor; 0 = adayın kesin olarak dışladığı konum.
- language (0–5): 5 = dil şartı karşılanıyor ya da yok; 0 = karşılanmıyor.

ALANLAR
- matched_skills / missing_skills: zorunlu ve tercih sebebi becerilerden adayda olan / olmayan.
- blockers: YALNIZCA ilanda açıkça yazan, puandan bağımsız engeller (ör. "AB çalışma izni
  şart", "vize sponsorluğu yok", "güvenlik izni gerekli", "ana dil seviyesinde Almanca").
  Tahmin etme; ilanda yoksa boş liste.
- reasoning: en fazla 3 kısa cümle (yaklaşık 600 karakteri geçme); puanı en çok neyin
  belirlediğini söyle.

SIRA
- `items` dizisine İLANLAR bölümündeki her ilan için tam bir öğe yaz; ilanların verildiği
  sırayı izle (ör. J1, J2, J3, …) ve bir ilanın öğesini bitirmeden sonrakine geçme.
- Yalnızca İLANLAR bölümündeki referansları kullan. Cevabın uzunluk sınırına takılırsa
  sorun değil: tamamlanan öğeler kaydedilir, kalanlar ayrıca istenir.

ADAY PROFİLİ
{{profile_block}}

İLANLAR
{{jobs_block}}

ÇIKTI ŞEMASI
{{output_schema}}
