"""Görev sözleşmeleri: istem şablonunu doldurma ve model çıktısını şemaya karşı doğrulama.

Kaynak `contracts/` klasörüdür. Şemaya uymayan çıktı
reddedilir; "düzeltilerek" kabul edilmez.
"""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

TASKS = frozenset(
    {
        "parse_job",
        "score_match",
        "generate_cv",
        "generate_cover_letter",
        "generate_email",
        "parse_cv",
        "translate_profile",
        "expand_queries",
    }
)
SCHEMA_BASE = "https://kerteriz.local/contracts/"
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")
# Güvenilmeyen metin bu etiketleri kapatıp istemin "talimat" kısmına taşamasın.
_UNTRUSTED_TAG = re.compile(r"<(/?)\s*(ilan|cv_metni)\b", re.IGNORECASE)
_JSON_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


class PromptError(Exception):
    """İstem şablonu doldurulamadı (eksik/fazla değişken, bilinmeyen görev)."""


class LLMOutputError(Exception):
    """Model çıktısı JSON değil ya da şemaya uymuyor. `problems` kullanıcıya gösterilebilir."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def contracts_dir() -> Path:
    env = os.environ.get("KERTERIZ_CONTRACTS_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[3] / "contracts"


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _check_task(task: str) -> None:
    if task not in TASKS:
        raise PromptError(f"bilinmeyen görev: {task}")


@lru_cache
def _registry() -> Registry:
    schemas = contracts_dir() / "schemas"
    return Registry().with_resources(
        (SCHEMA_BASE + p.name, Resource.from_contents(_load(p))) for p in schemas.glob("*.json")
    )


@lru_cache
def schema_for(task: str) -> dict[str, Any]:
    _check_task(task)
    return _load(contracts_dir() / "schemas" / f"{task}.json")


@lru_cache
def _validator(task: str) -> Draft202012Validator:
    return Draft202012Validator(schema_for(task), registry=_registry())


def neutralize_untrusted(text: str) -> str:
    """`<ilan>` / `<cv_metni>` etiketlerini metin içinde zararsız hâle getirir."""
    return _UNTRUSTED_TAG.sub(lambda m: f"‹{m.group(1)}{m.group(2)}", text)


def jobs_block(jobs: list[tuple[str, str]]) -> str:
    """[(job_ref, ilan_metni), ...] → her ilan kendi <ilan ref="J1"> bloğunda."""
    parts = []
    for ref, text in jobs:
        if not re.fullmatch(r"J\d+", ref):
            raise PromptError(f"geçersiz ilan referansı: {ref!r}")
        parts.append(f'<ilan ref="{ref}">\n{neutralize_untrusted(text)}\n</ilan>')
    return "\n\n".join(parts)


def render_prompt(task: str, variables: dict[str, str]) -> str:
    """Şablonu tek geçişte doldurur; değerlerin içindeki `{{...}}` yeniden işlenmez."""
    _check_task(task)
    prompts = contracts_dir() / "prompts"
    template = (prompts / f"{task}.md").read_text(encoding="utf-8")
    reserved = {"preamble", "output_schema"}
    if reserved & variables.keys():
        raise PromptError("preamble ve output_schema uygulama tarafından doldurulur")

    needed = set(_PLACEHOLDER.findall(template)) - reserved
    missing, extra = needed - variables.keys(), variables.keys() - needed
    if missing or extra:
        raise PromptError(f"eksik: {sorted(missing)}, fazla: {sorted(extra)}")

    values = {
        "preamble": (prompts / "_preamble.md").read_text(encoding="utf-8").strip(),
        "output_schema": json.dumps(schema_for(task), ensure_ascii=False, indent=2),
        # jobs_block zaten jobs_block() ile kurulmuş olmalı; diğerleri burada temizlenir.
        **{
            k: (v if k == "jobs_block" else neutralize_untrusted(str(v)))
            for k, v in variables.items()
        },
    }
    return _PLACEHOLDER.sub(lambda m: values[m.group(1)], template)


def extract_json(raw: str) -> Any:
    text = raw.strip()
    fence = _JSON_FENCE.search(text)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        where = f"satır {exc.lineno}, sütun {exc.colno}"
        raise LLMOutputError([f"geçerli JSON değil ({where})"]) from exc


def validate_data(task: str, data: Any) -> dict[str, Any]:
    errors = sorted(_validator(task).iter_errors(data), key=lambda e: list(e.path))
    if errors:
        raise LLMOutputError([f"{e.json_path}: {e.message}" for e in errors[:10]])
    return data


def validate_output(task: str, raw: str) -> dict[str, Any]:
    return validate_data(task, extract_json(raw))


def salvage_array(raw: str, key: str) -> list[Any]:
    """Yarıda kesilmiş cevaptan `"key": [ ... ` dizisinin TAM kapanmış öğelerini çıkarır.

    Hiçbir şey onarılmaz ya da tahmin edilmez: yalnızca kendi başına geçerli JSON olan öğeler
    döner; çağıran her birini ayrıca şemaya karşı doğrular. Kesik son öğe atılır.
    """
    m = re.search(r'"' + re.escape(key) + r'"\s*:\s*\[', raw)
    if not m:
        return []
    decoder = json.JSONDecoder()
    pos, out = m.end(), []
    while True:
        while pos < len(raw) and raw[pos] in " \t\r\n,":
            pos += 1
        if pos >= len(raw) or raw[pos] != "{":
            return out
        try:
            obj, pos = decoder.raw_decode(raw, pos)
        except json.JSONDecodeError:
            return out
        out.append(obj)
