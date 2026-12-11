{{preamble}}

GÖREV: expand_queries
Adayın profiline ve referans ilanlarına (landmark) bakarak iş arama sorguları üret.
Amaç, aynı işin farklı adlarla yayınlanan ilanlarını da bulmak.

- type = "title": hedef rolün farklı unvanları (Türkçe ve İngilizce).
- type = "skill": rolü belirleyen beceri ve araçlarla arama (ör. "Terraform", "SIEM").
- type = "adjacent": komşu roller; toplamın en fazla %20'si.
- Her sorgu kısa olsun (1–4 kelime); şehir ya da çalışma şekli ekleme, filtreleri
  uygulama ekler.
- Aynı sorgunun yakın tekrarlarını üretme.
- rationale: neden bu sorgu, en fazla bir cümle.
- En fazla {{max_queries}} sorgu üret.

ADAY PROFİLİ
{{profile_block}}

REFERANS İLANLAR
{{jobs_block}}

ÇIKTI ŞEMASI
{{output_schema}}
