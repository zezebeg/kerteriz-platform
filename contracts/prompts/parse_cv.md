{{preamble}}

GÖREV: parse_cv
Aşağıdaki CV metnini yapılandırılmış profile dönüştür.

- Her deneyim, eğitim, sertifika, dil ve proje ayrı bir öğe olsun.
- Ayrı bir "Beceriler" bölümündeki her beceri, kind = "skill" olan ayrı bir öğe olsun
  (title = beceri adı). Deneyim açıklamalarında geçen teknolojileri o deneyimin
  "skills" listesine de ekle.
- Tarihleri YYYY-MM ya da YYYY biçiminde yaz; "halen / present" için end = null.
- text alanında açıklamayı CV'nin dilinde, anlamını değiştirmeden aktar.
- Metinde olmayan bilgi ekleme.

<cv_metni>
{{cv_text}}
</cv_metni>

ÇIKTI ŞEMASI
{{output_schema}}
