"""Görev sözleşmelerini doğrular. CI'da ve yerelde çalışır.

Kontroller:
  1. Her şema geçerli bir JSON Schema (2020-12).
  2. Her örnek çıktı kendi şemasına uyuyor.
  3. Her istem şablonu {{preamble}} ve {{output_schema}} içeriyor; tanımsız yer tutucu yok.
  4. Her görevin şeması, şablonu ve örneği birlikte var.
  5. Bilinçli bozulmuş örnekler REDDEDİLİYOR (şemalar gevşek değil).

Kullanım: python contracts/validate_contracts.py
"""

from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).parent
SCHEMAS = ROOT / "schemas"
PROMPTS = ROOT / "prompts"
EXAMPLES = ROOT / "examples"
BASE = "https://kerteriz.local/contracts/"

TASKS = [
    "parse_job",
    "score_match",
    "generate_cv",
    "generate_cover_letter",
    "generate_email",
    "parse_cv",
    "translate_profile",
    "expand_queries",
]

# Şablonlarda izin verilen yer tutucular (uygulama bunları doldurur)
ALLOWED_PLACEHOLDERS = {
    "preamble",
    "output_schema",
    "jobs_block",
    "profile_block",
    "profile_items_block",
    "cv_text",
    "target_language_name",
    "source_language_name",
    "tone",
    "full_name",
    "email_context",
    "days_since",
    "max_queries",
}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def build_registry() -> Registry:
    resources = []
    for p in SCHEMAS.glob("*.json"):
        resources.append((BASE + p.name, Resource.from_contents(load(p))))
    return Registry().with_resources(resources)


def validator_for(task: str, registry: Registry) -> Draft202012Validator:
    schema = load(SCHEMAS / f"{task}.json")
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, registry=registry)


def main() -> int:
    errors: list[str] = []
    registry = build_registry()
    Draft202012Validator.check_schema(load(SCHEMAS / "_defs.json"))

    for task in TASKS:
        for path in (
            SCHEMAS / f"{task}.json",
            PROMPTS / f"{task}.md",
            EXAMPLES / f"{task}.json",
        ):
            if not path.exists():
                errors.append(f"{task}: eksik dosya {path.relative_to(ROOT)}")
        if errors and errors[-1].startswith(task):
            continue

        v = validator_for(task, registry)
        example = load(EXAMPLES / f"{task}.json")
        for e in v.iter_errors(example):
            errors.append(f"{task}: örnek şemaya uymuyor: {e.json_path}: {e.message}")

        # Negatif testler: şema bunları reddetmeli
        bad_extra = copy.deepcopy(example)
        bad_extra["uydurma_alan"] = 1
        if v.is_valid(bad_extra):
            errors.append(f"{task}: şema fazladan alanı kabul ediyor")
        bad_task = copy.deepcopy(example)
        bad_task["task"] = "baska_gorev"
        if v.is_valid(bad_task):
            errors.append(f"{task}: şema yanlış görev adını kabul ediyor")

        prompt = (PROMPTS / f"{task}.md").read_text(encoding="utf-8")
        found = set(re.findall(r"\{\{(\w+)\}\}", prompt))
        for needed in ("preamble", "output_schema"):
            if needed not in found:
                errors.append(f"{task}: şablonda {{{{{needed}}}}} yok")
        for unknown in sorted(found - ALLOWED_PLACEHOLDERS):
            errors.append(f"{task}: şablonda tanımsız yer tutucu {{{{{unknown}}}}}")
        if re.search(r"\{\{[^}]*$", prompt):
            errors.append(f"{task}: şablonda kapanmamış yer tutucu")

    # Göreve özel negatif testler
    v = validator_for("score_match", registry)
    bad = load(EXAMPLES / "score_match.json")
    bad["items"][0]["scores"]["required_skills"] = 41
    if v.is_valid(bad):
        errors.append("score_match: 40'ı aşan zorunlu beceri puanı kabul edildi")

    v = validator_for("generate_cv", registry)
    bad = load(EXAMPLES / "generate_cv.json")
    bad["experience"][0]["bullets"][0]["sources"] = []
    if v.is_valid(bad):
        errors.append("generate_cv: kaynaksız madde kabul edildi (uydurma koruması yok)")

    v = validator_for("parse_job", registry)
    bad = load(EXAMPLES / "parse_job.json")
    bad["items"][0]["job_ref"] = "3f2a9c1e-uuid"
    if v.is_valid(bad):
        errors.append("parse_job: kısa referans yerine UUID kabul edildi")

    if errors:
        print("SÖZLEŞME HATALARI:")
        for e in errors:
            print(" -", e)
        return 1
    print(f"Tüm sözleşmeler geçerli ({len(TASKS)} görev).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
