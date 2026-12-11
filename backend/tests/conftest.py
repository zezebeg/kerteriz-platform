import asyncio
import base64
import os
import sys

# Testler gerçek sırlara ihtiyaç duymaz. Değerler bilerek düşük entropili: sır tarayıcısı
# (gitleaks) bunları gerçek anahtar sanıp CI'ı kırmasın.
os.environ.setdefault("SUPABASE_URL", "http://localhost:54321")
os.environ.setdefault("SUPABASE_ANON_KEY", "test")
os.environ.setdefault("KERTERIZ_MASTER_KEY", base64.b64encode(b"a" * 32).decode())
os.environ.setdefault("DATABASE_URL_API", "postgresql://test@localhost/test")
os.environ.setdefault("DATABASE_URL_WORKER", "postgresql://test@localhost/test")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "test")

# Windows: psycopg'nin async modu varsayılan Proactor döngüsüyle çalışmaz (TestClient dahil).
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
