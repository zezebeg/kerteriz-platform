# Kurulum (Windows 10)

Komutlar PowerShell içindir. Docker GEREKMEZ; veritabanı Supabase bulutta çalışır.

## 1. Araçlar

Kurulu olup olmadığını kontrol et; yoksa kur:

```powershell
git --version        # yoksa: https://git-scm.com
python --version     # 3.12 ya da üstü; kurulumda "Add python.exe to PATH" işaretli olsun
node --version       # 22 LTS
```

## 2. Repoyu indir

```powershell
cd C:\projeler            # istediğin klasör
git clone <bu reponun adresi> kerteriz
cd kerteriz
```

## 3. Supabase projesi

1. https://supabase.com → New project → ad: `kerteriz`, bölge: sana yakın bir bölge (ör. **Central EU (Frankfurt)**).
   Anahtar adları panelde "anon/service_role" ya da yeni adlarıyla "Publishable/Secret" olarak
   görünebilir; `.env.example`'daki açıklamaya bak.
2. Veritabanı şifresini güvenli bir yere kaydet.
3. Şemayı uygula — iki yoldan biri:
   - **CLI ile (önerilen):**
     ```powershell
     npx supabase login
     npx supabase link --project-ref <proje-ref>
     npx supabase db push
     ```
   - **Panelden:** SQL Editor → `supabase/migrations/` altındaki dosyaları **ad sırasıyla**
     (önce `20261208000000_initial_schema.sql`) tek tek yapıştır → Run.
4. `supabase/tests/supabase_shim.sql` dosyasını gerçek projeye **ASLA** çalıştırma.
5. Repoya sonradan yeni migration eklenirse: CLI ile `npx supabase db push`,
   ya da panelde SQL Editor'a yalnızca YENİ dosyanın içeriğini yapıştırıp Run.

## 4. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy ..\.env.example .env      # sonra .env'i Supabase panelindeki değerlerle doldur
pytest -q
uvicorn kerteriz.main:app --reload --loop asyncio:SelectorEventLoop
```

`--loop asyncio:SelectorEventLoop` Windows için şart: veritabanı sürücüsü (psycopg) varsayılan
Windows döngüsüyle çalışmaz.

"Önerilen İlanlar" sayfasında ilk "Sıralamayı güncelle" anlam modelini (multilingual-e5-small,
~120 MB) Hugging Face'ten bir kez indirir; sonra kullanıcı önbelleğinde kalır ve internet gerekmez.

Tarayıcıda http://localhost:8000/health → `{"status":"ok", ...}`

> PowerShell betik çalıştırmayı engellerse:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### İlk doğrulama: iş kuyruğu bağlantısı
İşçinin `DATABASE_URL_WORKER` (session modu, port **5432**) ile bağlanıp LISTEN/NOTIFY
kullanabildiğini ve Procrastinate'in bir işi çalıştırabildiğini doğrular.

```powershell
cd backend
# 1) .env içinde DATABASE_URL_WORKER session pooler adresi (port 5432) olsun
# 2) Procrastinate tablolarını Supabase'e bir kez kur (.env'i kendisi okur):
procrastinate --app=kerteriz.queue.app schema --apply
# 3) Testi çalıştır; adresi yalnızca bu PowerShell oturumu için ver:
$env:QUEUE_TEST_DATABASE_URL = "<DATABASE_URL_WORKER ile aynı adres>"
pytest -q tests/test_queue_connectivity.py -rs
```

Beklenen: `4 passed`. `skipped` görürsen `QUEUE_TEST_DATABASE_URL` boştur.
NOTIFY testi düşerse adres büyük ihtimalle 6543 (transaction havuzu) ile bitiyordur.

### Kimlik doğrulama (JWT)
Supabase panelinde **Project Settings → JWT Keys** altında "Current key" ECC (P-256) ya da RSA
olmalı; backend jetonları yalnızca JWKS ile doğrular, eski HS256 paylaşılan sırrı kullanılmaz.
Uç noktayı denemek için: `http://localhost:8000/me` jetonsuz çağrılınca 401 döner; arayüzden
giriş yapılmış bir kullanıcının jetonuyla (`Authorization: Bearer ...`) kullanıcı kimliğini döner.

### İlan kaynakları (Sürüm 2)
Greenhouse, Lever ve Ashby anahtarsız çalışır: Profil → Kaynaklar bölümünde kaynağı aç ve
takip ettiğin şirketlerin kısa adlarını yaz (ör. `boards.greenhouse.io/gitlab` → `gitlab`).

Jooble ücretsiz bir API anahtarı ister (jooble.org/api/about). Anahtarı `backend/.env`'e
`JOOBLE_API_KEY=...` satırıyla ekle ve backend'i yeniden başlat. Anahtar yalnızca sunucuda
kalır; yoksa Jooble arayüzde kapalı görünür, diğer kaynaklar çalışmaya devam eder.

Careerjet de ücretsiz yayıncı anahtarı ister. `backend/.env`'e üç şey gerekir:
`CAREERJET_API_KEY=...`, kayıttaki web sitesi `CAREERJET_REFERER=https://...` (API her istekte
bunu ister) ve Careerjet panelinde, isteğin çıktığı internet bağlantısının IP adresi izinli
listede olmalı. Ev bağlantısında IP değişirse Careerjet 403 döner; paneldeki adresi güncelle.

## 5. Frontend

```powershell
cd frontend
npm install
copy .env.example .env.local   # doldur: yalnızca herkese açık değerler
npm run dev
```

http://localhost:5173

## 6. Pre-commit (sır sızıntısına karşı)

```powershell
pip install pre-commit
pre-commit install
```

## 7. Sözleşme doğrulaması

LLM görevlerinin şemaları, istem şablonları ve örnekleri `contracts/` altındadır. Değiştirince doğrula:

```powershell
pip install jsonschema
python contracts\validate_contracts.py
```

## RAM notu (8 GB)
Geliştirme sırasında aynı anda: backend + frontend dev sunucusu + editör + tarayıcı rahat sığar.
Anlam modeli (e5-small) çalışırken yaklaşık 1 GB RAM kullanır; gereksiz sekmeleri kapat.
