# Kerteriz

> **Kerteriz**: denizcilikte bilinen noktalara bakarak kendi konumunu belirlemek.

Kerteriz, iş arayanlar için bir başvuru asistanıdır. İlanları birçok kaynaktan tek yerde toplar,
profiline göre gerekçeli bir uyum skoruyla sıralar, istediğin ilana özel CV, ön yazı ve mail
taslağı hazırlar ve başvurularını hatırlatıcılarla takip eder.

> **English summary:** Kerteriz is a job-application assistant. It collects postings from several
> job boards and ATS APIs, ranks them against your profile with an explainable match score and
> local semantic embeddings, drafts a tailored CV / cover letter / email on request, and tracks
> applications with reminders. Stack: FastAPI, React + Vite + TypeScript, Supabase (PostgreSQL
> with Row-Level Security). The documentation below is in Turkish.

![Giriş ekranı](docs/gorseller/giris.png)

## Özellikler

- **Profil:** CV yükle (PDF, DOCX, TXT), ayrıştırılan taslağı onayla; Türkçe ve İngilizce profil.
- **İlan toplama:** "Şimdi tara" ile Jooble, Careerjet, Greenhouse, Lever, Ashby, SmartRecruiters,
  Remotive, Himalayas, Jobicy, Remote OK ve Arbeitnow'dan ilan çekme. Elle ilan ekleme de var.
- **Sorgu genişletme:** hedef rollerinden ek arama sorguları üretir.
- **Uyum skoru:** her ilan için 100 üzerinden, bileşenlere ayrılmış ve gerekçeli puan
  (zorunlu beceriler, rol, kıdem, konum, dil...). Karar: *Öner*, *Sen bak* ya da *Atla*.
- **Önerilen ilanlar:** yerel anlam modeliyle (`multilingual-e5-small`, CPU) profiline ve
  beğendiğin referans ilanlara en yakın ilanlar; ara sıra farklı "keşif" ilanları.
- **Belgeler:** ilana özel CV, ön yazı ve mail taslağı, yalnızca butona basınca. Word olarak
  indirilebilir ya da PDF olarak yazdırılabilir. CV'deki her parça profildeki bir kayda dayanmak
  zorundadır; uydurma bilgi şema doğrulamasından geçemez.
- **Başvuru takibi:** durumlar (kaydedildi, başvuruldu, mülakat, teklif, red...) ve otomatik
  hatırlatıcılar.
- **Güvenlik:** her kullanıcı tablosunda satır düzeyinde erişim kuralları (RLS), iletişim
  bilgileri için zarf şifreleme (envelope encryption), ilan metinleri güvenilmeyen veri olarak
  işlenir (prompt injection'a karşı).

| İlanlar | Önerilen ilanlar |
|---|---|
| ![İlanlar](docs/gorseller/ilanlar.png) | ![Önerilen ilanlar](docs/gorseller/onerilen.png) |

| İlan detayı, skor ve belgeler | Başvurular |
|---|---|
| ![İlan detayı](docs/gorseller/ilan-detay.png) | ![Başvurular](docs/gorseller/basvurular.png) |

## Mimari

```
frontend/   React + Vite + TypeScript arayüz (Supabase Auth ile giriş)
backend/    FastAPI API, ilan kaynağı adaptörleri, skor, belge üretimi, embedding
supabase/   veritabanı şeması (migration'lar) ve RLS testleri
contracts/  LLM görevlerinin JSON şemaları, istem şablonları, örnekler ve doğrulayıcı
docs/       kurulum rehberi ve ekran görüntüleri
```

- Veritabanı ve kimlik doğrulama Supabase'te (bulut) çalışır; Docker gerekmez.
- **LLM katmanı sağlayıcıdan bağımsızdır.** Varsayılan `manual` modda uygulama istemi (prompt)
  hazırlar; sen bunu istediğin sohbet arayüzüne yapıştırır, cevabı geri yapıştırırsın.
  Bu modda hiçbir LLM anahtarı gerekmez ve hiçbir dış servise istek gitmez.

## Gereksinimler

| Araç | Sürüm |
|---|---|
| Python | 3.12 ya da üstü |
| Node.js | 22 LTS |
| Git | herhangi güncel sürüm |
| Supabase hesabı | ücretsiz plan yeterli |

Rehber Windows 10 ve PowerShell için yazıldı; macOS ve Linux'ta da komutlar benzerdir.
En az 8 GB RAM önerilir (anlam modeli yaklaşık 1 GB kullanır).

## Hızlı kurulum

Ayrıntılı, adım adım rehber: **[docs/KURULUM.md](docs/KURULUM.md)**. Kısaca:

### 1. Supabase projesini hazırla

1. [supabase.com](https://supabase.com) üzerinde yeni bir proje aç ve veritabanı şifresini kaydet.
2. Şemayı uygula:
   ```powershell
   npx supabase login
   npx supabase link --project-ref <proje-ref>
   npx supabase db push
   ```
   (Ya da panelde SQL Editor'a `supabase/migrations/` dosyalarını ad sırasıyla yapıştırıp çalıştır.)
3. **Project Settings → JWT Keys** altında güncel anahtar ECC (P-256) ya da RSA olmalı.

### 2. Ortam değişkenlerini doldur

```powershell
copy .env.example backend\.env
copy frontend\.env.example frontend\.env.local
```

Değerleri kendi Supabase panelinden doldur. Hangi değerin nereden geldiği dosyaların içinde
yazıyor.

| Değişken | Zorunlu mu? | Nereden? |
|---|---|---|
| `SUPABASE_URL`, `SUPABASE_ANON_KEY` | Evet | Supabase → Project Settings → API |
| `SUPABASE_SERVICE_ROLE_KEY` | Yalnızca iş kuyruğu işçisi için | Supabase → Project Settings → API |
| `DATABASE_URL_API` | Evet | Supabase → Connect → Transaction pooler (port 6543) |
| `DATABASE_URL_WORKER` | Yalnızca iş kuyruğu için | Supabase → Connect → Session pooler (port 5432) |
| `KERTERIZ_MASTER_KEY` | Evet | Kendin üret (komut `.env.example` içinde) |
| `JOOBLE_API_KEY` | Hayır | [jooble.org/api/about](https://jooble.org/api/about) (ücretsiz) |
| `CAREERJET_API_KEY`, `CAREERJET_REFERER` | Hayır | Careerjet yayıncı hesabı (ücretsiz) |

Anahtarı olmayan kaynaklar arayüzde kapalı görünür, diğerleri çalışmaya devam eder.
Greenhouse, Lever, Ashby, SmartRecruiters ve uzaktan iş panoları anahtar istemez.

> ⚠️ `.env` ve `.env.local` dosyaları `.gitignore` ile depodan dışlanır. Gerçek anahtarlarını
> asla `.env.example` dosyalarına ya da koda yazma. `service_role` / secret anahtar asla
> frontend'e konmaz.

### 3. Backend'i çalıştır

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
uvicorn kerteriz.main:app --reload --loop asyncio:SelectorEventLoop
```

`--loop asyncio:SelectorEventLoop` Windows'ta gereklidir. Kontrol: http://localhost:8000/health

### 4. Frontend'i çalıştır

Yeni bir terminalde:

```powershell
cd frontend
npm install
npm run dev
```

Tarayıcıda http://localhost:5173 adresini aç, hesap oluştur ve Profil sayfasından başla.

### 5. İlk kullanım

1. **Profil → Temel bilgiler:** CV'ni yükle ya da bilgileri elle gir, hedef rollerini yaz.
2. **Profil → Arama ve kaynaklar:** kullanmak istediğin kaynakları aç; ATS kaynakları için takip
   ettiğin şirketlerin kısa adlarını ekle (ör. `boards.greenhouse.io/gitlab` → `gitlab`).
3. **İlanlar → Şimdi tara:** ilanları topla, seçip toplu puanla.
4. **Önerilen:** "Sıralamayı güncelle" ilk seferde anlam modelini (~120 MB) bir kez indirir.
5. Bir ilanın detayında belge üret, başvurunca **Başvurdum olarak işaretle**.

## Testler ve kontroller

```powershell
# Backend (veritabanı gerektiren testler bağlantı adresi yoksa atlanır)
cd backend
pytest -q
ruff check .

# Frontend
cd frontend
npm run typecheck
npm run lint
npm run build

# LLM sözleşmeleri
pip install jsonschema
python contracts\validate_contracts.py
```

GitHub Actions, main dalına her push'ta ve her pull request'te bu kontrolleri, gitleaks ile sır taramasını ve yerel bir Supabase
üzerinde RLS izolasyon testlerini çalıştırır. Yerelde sır sızıntısına karşı:
`pip install pre-commit` ve `pre-commit install`.

## Bilinen sınırlar

- LLM varsayılan olarak elle (kopyala-yapıştır) modda çalışır; otomatik bir LLM sağlayıcısı
  bağlanabilecek şekilde tasarlandı ama bu sürümde yok.
- Careerjet, istek atılan internet bağlantısının IP adresinin panelde izinli olmasını ister;
  ev bağlantısında IP değişirse 403 döner.
- Anahtar istemeyen ilan kaynaklarının hızı ve kapsamı o servislerin kendi sınırlarına bağlıdır.

## Lisans ve kullanım

Bu repo herhangi bir açık kaynak lisansı **içermez**. Kod incelemeye açıktır, ancak tüm hakları
saklıdır. Kopyalamak, değiştirmek ya da ticari olarak kullanmak isteyen kişi ve kurumların önce
repo sahibiyle GitHub üzerinden iletişime geçmesi gerekir.
