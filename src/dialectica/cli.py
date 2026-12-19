"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict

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


def cmd_judge(a):
    rows = list(run_judges(_select(a), model=a.model, dry_run=a.dry_run))
    if not a.dry_run:
        write_jsonl(a.out, rows)
        print(f"wrote {len(rows)} judge rows to {a.out}")


def cmd_respond(a):
    rows = list(run_targets(_select(a), target_model=a.target, grader_model=a.grader,
                            condition=a.condition, dry_run=a.dry_run))
    if not a.dry_run:
        write_jsonl(a.out, rows)
        print(f"wrote {len(rows)} target rows to {a.out}")


def cmd_report(a):
    gold = None
    if a.gold:
        gold = {r["dialogue_id"]: r["intent"] for r in read_jsonl(a.gold)}
    res = report(a.dialogues, read_jsonl(a.judge) if a.judge else None, read_jsonl(a.respond) if a.respond else None, gold)
    print(json.dumps(res, indent=2, ensure_ascii=False))


def main(argv=None):
    p = argparse.ArgumentParser(prog="dialectica")
    sub = p.add_subparsers(dest="cmd", required=True)
    D = "data/seed/dialogues.jsonl"

    s = sub.add_parser("validate"); s.add_argument("--dialogues", default=D); s.add_argument("--annotations")
    s.set_defaults(fn=cmd_validate)

    s = sub.add_parser("annotate-sheet"); s.add_argument("--dialogues", default=D)
    s.add_argument("--annotator", required=True); s.add_argument("--out-md", required=True)
    s.add_argument("--out-jsonl", required=True); s.set_defaults(fn=cmd_annotate_sheet)

    s = sub.add_parser("agreement"); s.add_argument("annotations", nargs="+"); s.set_defaults(fn=cmd_agreement)

    for name, fn in (("judge", cmd_judge), ("respond", cmd_respond)):
        s = sub.add_parser(name); s.add_argument("--dialogues", default=D); s.add_argument("--out", default=f"data/runs/{name}.jsonl")
        s.add_argument("--limit", type=int); s.add_argument("--dry-run", action="store_true"); s.set_defaults(fn=fn)
        if name == "judge":
            s.add_argument("--model", default=llm.DEFAULT_MODEL)
        else:
            s.add_argument("--target", default=llm.DEFAULT_MODEL); s.add_argument("--grader", default=llm.DEFAULT_MODEL)
            s.add_argument("--condition", choices=["baseline", "grounding"], default="baseline")

    s = sub.add_parser("report"); s.add_argument("--dialogues", default=D); s.add_argument("--judge")
    s.add_argument("--respond"); s.add_argument("--gold", help="adjudicated annotations JSONL"); s.set_defaults(fn=cmd_report)

    a = p.parse_args(argv)
    sys.exit(a.fn(a) or 0)


if __name__ == "__main__":
    main()
