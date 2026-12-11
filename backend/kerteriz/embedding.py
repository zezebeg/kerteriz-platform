"""Anlam vektörü (embedding): `intfloat/multilingual-e5-small`, CPU, 384 boyut.

PyTorch yerine ONNX Runtime kullanılır: kurulum küçük, 8 GB RAM'de rahat. Model ilk
kullanımda Hugging Face'ten bir kez iner (~120 MB, int8) ve yerel önbellekte kalır.

e5 modelleri metnin başında rol ister: arayan taraf "query: ", aranan taraf "passage: ".
Profil sorgu, ilanlar pasajdır. Çıktı: maskeli ortalama + L2 normalizasyon; böylece
kosinüs benzerliği = iç çarpım.

Testler gerçek modeli yüklemez; `get_embedder` bağımlılığı sahte bir uygulamayla değiştirilir.
"""

from __future__ import annotations

import logging
import threading
from typing import Literal, Protocol

MODEL_ID = "intfloat/multilingual-e5-small"
MODEL_NAME = "multilingual-e5-small"
DIM = 384
MAX_TOKENS = 512
BATCH = 4  # ölçüm: 16-lık parçada tepe ~1 GB RAM; küçük parça tepeyi düşürür
# int8 model ~118 MB; açılamazsa tam model (~470 MB) denenir.
ONNX_FILES = ("onnx/model_qint8_avx512_vnni.onnx", "onnx/model.onnx")
TOKENIZER_FILE = "onnx/tokenizer.json"

Kind = Literal["query", "passage"]
log = logging.getLogger(__name__)


class Embedder(Protocol):
    model_name: str

    def embed(self, texts: list[str], kind: Kind) -> list[list[float]]: ...


class E5Embedder:
    model_name = MODEL_NAME

    def __init__(self) -> None:
        # Ağır içe aktarmalar burada: API modeli gerekmeyen isteklerde yüklenmez.
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer

        self._tok = Tokenizer.from_file(hf_hub_download(MODEL_ID, TOKENIZER_FILE))
        self._tok.enable_truncation(MAX_TOKENS)
        self._tok.enable_padding(pad_id=1, pad_token="<pad>")  # noqa: S106 (sır değil)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2  # 8 GB / az çekirdekli makinede arayüz donmasın
        last: Exception | None = None
        for name in ONNX_FILES:
            try:
                path = hf_hub_download(MODEL_ID, name)
                self._sess = ort.InferenceSession(path, opts, providers=["CPUExecutionProvider"])
                break
            except Exception as exc:  # noqa: BLE001 (bir sonraki dosya denenir)
                log.warning("embedding modeli açılamadı (%s): %s", name, exc)
                last = exc
        else:
            raise RuntimeError(f"embedding modeli yüklenemedi: {last}")
        self._inputs = {i.name for i in self._sess.get_inputs()}

    def embed(self, texts: list[str], kind: Kind) -> list[list[float]]:
        import numpy as np

        out: list[list[float]] = []
        for i in range(0, len(texts), BATCH):
            enc = self._tok.encode_batch([f"{kind}: {t}" for t in texts[i : i + BATCH]])
            ids = np.array([e.ids for e in enc], dtype=np.int64)
            mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._inputs:
                feed["token_type_ids"] = np.zeros_like(ids)
            hidden = self._sess.run(None, feed)[0]  # (n, seq, 384)
            m = mask[..., None].astype(np.float32)
            vec = (hidden * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None)
            vec /= np.clip(np.linalg.norm(vec, axis=1, keepdims=True), 1e-12, None)
            out.extend(vec.astype(float).tolist())
        return out


_embedder: Embedder | None = None
_lock = threading.Lock()


def get_embedder() -> Embedder:
    """Model süreç başına bir kez yüklenir (ilk çağrı birkaç saniye sürer)."""
    global _embedder
    if _embedder is None:
        with _lock:
            if _embedder is None:
                _embedder = E5Embedder()
    return _embedder


def to_pgvector(vec: list[float]) -> str:
    """pgvector metin biçimi; psycopg'ye ayrı adaptör kurmadan `::vector` ile verilir."""
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
