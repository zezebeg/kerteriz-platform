"""Backend OpenAPI şemasını dosyaya yazar; arayüz TS tipleri bundan üretilir.

Kullanım (backend klasöründe):  python scripts/export_openapi.py ../frontend/openapi.json
Gerçek sır gerekmez: yalnızca şema üretilir, sunucu başlatılmaz.
"""

from __future__ import annotations

import base64
import json
import os
import sys

for key, value in {
    "SUPABASE_URL": "http://localhost:54321",
    "SUPABASE_ANON_KEY": "openapi",
    "KERTERIZ_MASTER_KEY": base64.b64encode(b"o" * 32).decode(),
    "DATABASE_URL_API": "postgresql://openapi@localhost/openapi",
}.items():
    os.environ.setdefault(key, value)

from kerteriz.main import app  # noqa: E402

out = sys.argv[1] if len(sys.argv) > 1 else "openapi.json"
with open(out, "w", encoding="utf-8") as f:
    json.dump(app.openapi(), f, ensure_ascii=False, indent=2, sort_keys=True)
    f.write("\n")
print(f"yazıldı: {out}")
