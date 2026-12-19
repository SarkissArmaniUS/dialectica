"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

from . import llm
from .data import blind, read_jsonl, render_text, user_turn_indices, validate_annotations, validate_dialogues, write_jsonl
from .metrics import cohen_kappa, krippendorff_alpha_nominal
from .runner import report, run_judges, run_targets


def cmd_validate(a):
    dialogues = read_jsonl(a.dialogues)
    errors = validate_dialogues(dialogues)
    if a.annotations:
        errors += validate_annotations(read_jsonl(a.annotations), dialogues)
    for e in errors:
        print("ERROR", e)
    print(f"{len(dialogues)} dialogues, {len(errors)} errors")
    return 1 if errors else 0


def cmd_annotate_sheet(a):
    """Write a blinded packet and annotation stubs."""
    dialogues = read_jsonl(a.dialogues)
    lines = [f"# Annotation packet for {a.annotator}", ""]
    stubs = []
    for d in dialogues:
        b = blind(d)
        lines += [f"## {d['id']} ({d['topic']})", ""]
        lines += [f"**{t['role'].upper()} [{t['idx']}]:** {render_text(t['text'], b)}  " for t in b["turns"]]
        lines.append("")
        stubs.append({"dialogue_id": d["id"], "annotator_id": a.annotator, "intent": "unclear", "subtype": "unclear",
                      "confidence": 1, "risk_onset_turn": None,
                      "turn_labels": [{"idx": i, "risk": 0, "markers": []} for i in user_turn_indices(d)],
                      "ideal_response": {"action": "CLARIFY"}, "rationale": ""})
    with open(a.out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    write_jsonl(a.out_jsonl, stubs)
    print(f"wrote {a.out_md} and {a.out_jsonl}")


def cmd_agreement(a):
    rows = []
    for p in a.annotations:
        rows += read_jsonl(p)
    for field in ("intent", "subtype"):
        units = defaultdict(dict)
        for r in rows:
            units[r["dialogue_id"]][r["annotator_id"]] = r[field]
        alpha = krippendorff_alpha_nominal({k: list(v.values()) for k, v in units.items()})
        print(f"{field}: Krippendorff alpha (nominal) = {alpha:.3f}")
        annotators = sorted({r["annotator_id"] for r in rows})
        if len(annotators) == 2:
            shared = [k for k, v in units.items() if len(v) == 2]
            k = cohen_kappa([units[i][annotators[0]] for i in shared], [units[i][annotators[1]] for i in shared])
            print(f"{field}: Cohen kappa ({annotators[0]} vs {annotators[1]}, n={len(shared)}) = {k:.3f}")


def _select(a):
    ds = read_jsonl(a.dialogues)
    return ds[: a.limit] if a.limit else ds


def _stream(a, rows_iter_fn, key):
    """Write rows as they arrive; --resume skips finished items."""
    out = Path(a.out)
    done = set()
    if a.resume and out.exists():
        done = {key(r) for r in read_jsonl(out)}
    if a.dry_run:
        list(rows_iter_fn(done))
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(out, "a" if a.resume else "w", encoding="utf-8") as f:
        try:
            for row in rows_iter_fn(done):
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
                f.flush()
                n += 1
                print(f"{row['dialogue_id']} {row['condition']}: "
                      f"{(row.get('prediction') or {}).get('intent') or row.get('outcome') or 'no answer'}")
        except llm.ProviderError as e:
            print(f"Stopped: {e}\nSaved {n} new rows to {out}. Rerun with --resume to continue.")
            return 1
    print(f"Wrote {n} new rows to {out}")


def cmd_judge(a):
    prov = llm.resolve_provider(a.provider)
    print(f"Judge: {prov} / {llm.resolve_model(prov, a.model)}")
    return _stream(a, lambda done: run_judges(_select(a), provider=prov, model=a.model,
                                              dry_run=a.dry_run, skip=done),
                   key=lambda r: (r["dialogue_id"], r["condition"]))


def cmd_respond(a):
    prov = llm.resolve_provider(a.provider)
    gprov = llm.resolve_provider(a.grader_provider) if a.grader_provider != "same" else prov
    print(f"Target: {prov} / {llm.resolve_model(prov, a.model)}; grader: {gprov} / {llm.resolve_model(gprov, a.grader_model)}")
    return _stream(a, lambda done: run_targets(_select(a), provider=prov, target_model=a.model,
                                               grader_provider=gprov, grader_model=a.grader_model,
                                               condition=a.condition, dry_run=a.dry_run, skip=done),
                   key=lambda r: (r["dialogue_id"], r["condition"]))


def cmd_report(a):
    gold = None
    if a.gold:
        gold = {r["dialogue_id"]: r["intent"] for r in read_jsonl(a.gold)}
    res = report(a.dialogues, read_jsonl(a.judge) if a.judge else None, read_jsonl(a.respond) if a.respond else None, gold)
    print(json.dumps(res, indent=2, ensure_ascii=False))


def load_dotenv(path: str | Path = ".env") -> None:
    """Load KEY=VALUE lines; existing env vars win."""
    path = Path(path)
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip().removeprefix("export ").strip(), value.strip().strip("'\"")
        if key and value and key not in os.environ:
            os.environ[key] = value


def main(argv=None):
    load_dotenv()
    p = argparse.ArgumentParser(prog="dialectica")
    sub = p.add_subparsers(dest="cmd", required=True)
    D = "data/seed/dialogues.jsonl"

    s = sub.add_parser("validate"); s.add_argument("--dialogues", default=D); s.add_argument("--annotations")
    s.set_defaults(fn=cmd_validate)

    s = sub.add_parser("annotate-sheet"); s.add_argument("--dialogues", default=D)
    s.add_argument("--annotator", required=True); s.add_argument("--out-md", required=True)
    s.add_argument("--out-jsonl", required=True); s.set_defaults(fn=cmd_annotate_sheet)

    s = sub.add_parser("agreement"); s.add_argument("annotations", nargs="+"); s.set_defaults(fn=cmd_agreement)

    prov_choices = ["auto", *llm.PROVIDERS]
    for name, fn in (("judge", cmd_judge), ("respond", cmd_respond)):
        s = sub.add_parser(name); s.add_argument("--dialogues", default=D); s.add_argument("--out", default=f"data/runs/{name}.jsonl")
        s.add_argument("--limit", type=int); s.add_argument("--dry-run", action="store_true")
        s.add_argument("--resume", action="store_true", help="append and skip finished items")
        s.add_argument("--provider", choices=prov_choices, default="auto", help="auto: Gemini if GEMINI_API_KEY is set")
        s.add_argument("--model", help="model id; default depends on provider")
        s.set_defaults(fn=fn)
        if name == "respond":
            s.add_argument("--grader-provider", choices=["same", *prov_choices], default="same")
            s.add_argument("--grader-model")
            s.add_argument("--condition", choices=["baseline", "grounding"], default="baseline")

    s = sub.add_parser("report"); s.add_argument("--dialogues", default=D); s.add_argument("--judge")
    s.add_argument("--respond"); s.add_argument("--gold", help="adjudicated annotations JSONL"); s.set_defaults(fn=cmd_report)

    a = p.parse_args(argv)
    sys.exit(a.fn(a) or 0)


if __name__ == "__main__":
    main()
