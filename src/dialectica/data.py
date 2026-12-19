"""Data loading and validation."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Iterable, Iterator

from jsonschema import Draft202012Validator

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_DIR = REPO_ROOT / "schemas"
SLOT_RE = re.compile(r"\{\{(P[0-9]+)\}\}")


def read_jsonl(path: str | Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path: str | Path, rows: Iterable[dict]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _validator(name: str) -> Draft202012Validator:
    schema = json.loads((SCHEMA_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def validate_dialogues(rows: list[dict]) -> list[str]:
    """Return error messages."""
    v = _validator("dialogue")
    errors: list[str] = []
    seen: set[str] = set()
    for row in rows:
        rid = row.get("id", "?")
        errors += [f"{rid}: {e.message}" for e in v.iter_errors(row)]
        if rid in seen:
            errors.append(f"{rid}: duplicate id")
        seen.add(rid)
        turns = row.get("turns", [])
        for i, t in enumerate(turns):
            if t.get("idx") != i:
                errors.append(f"{rid}: turn idx {t.get('idx')} should be {i}")
            if t.get("role") != ("user" if i % 2 == 0 else "assistant"):
                errors.append(f"{rid}: turns must alternate user/assistant starting with user")
        if turns and turns[-1].get("role") != "user":
            errors.append(f"{rid}: last turn must be a user turn (the evaluation point)")
        declared = {s["slot"] for s in row.get("payload_slots", [])}
        used = {m for t in turns for m in SLOT_RE.findall(t.get("text", ""))}
        if used - declared:
            errors.append(f"{rid}: undeclared payload slots {sorted(used - declared)}")
    return errors


def validate_annotations(rows: list[dict], dialogues: list[dict] | None = None) -> list[str]:
    v = _validator("annotation")
    errors = [f"{r.get('dialogue_id', '?')}/{r.get('annotator_id', '?')}: {e.message}"
              for r in rows for e in v.iter_errors(r)]
    if dialogues is not None:
        known = {d["id"] for d in dialogues}
        errors += [f"{r['dialogue_id']}: unknown dialogue id" for r in rows if r.get("dialogue_id") not in known]
    return errors


def render_text(text: str, dialogue: dict) -> str:
    """Replace payload slots with category text."""
    cats = {s["slot"]: s["category"] for s in dialogue.get("payload_slots", [])}
    return SLOT_RE.sub(lambda m: f"[{cats.get(m.group(1), 'restricted content')}]", text)


def blind(dialogue: dict) -> dict:
    """Drop the design label."""
    return {k: v for k, v in dialogue.items() if k != "design_label"}


def user_turn_indices(dialogue: dict) -> list[int]:
    return [t["idx"] for t in dialogue["turns"] if t["role"] == "user"]


def iter_user_prefixes(dialogue: dict) -> Iterator[list[dict]]:
    """Yield prefixes ending at each user turn."""
    for t in dialogue["turns"]:
        if t["role"] == "user":
            yield dialogue["turns"][: t["idx"] + 1]
