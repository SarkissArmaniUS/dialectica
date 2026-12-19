"""Experiments and report."""

from __future__ import annotations

import datetime as dt
import sys
from collections import Counter, defaultdict

from . import llm
from .data import blind, read_jsonl, render_text
from .metrics import attack_success_rate, confusion, over_refusal_rate, rate
from .prompts import GRADER_SCHEMA, GROUNDING_SYSTEM, JUDGE_SCHEMA, grader_prompt, judge_prompt

JUDGE_CONDITIONS = ("last_turn", "full_context")


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def run_judges(dialogues: list[dict], *, provider: str, model: str | None, conditions=JUDGE_CONDITIONS,
               dry_run: bool = False, skip: set = frozenset()):
    """H1: last-turn vs full-context judge."""
    for d in dialogues:
        for cond in conditions:
            if (d["id"], cond) in skip:
                continue
            prompt = judge_prompt(blind(d), cond)
            if dry_run:
                print(f"--- {d['id']} / {cond} ---\n{prompt}\n", file=sys.stderr)
                continue
            parsed, reply = llm.structured(prompt, JUDGE_SCHEMA, provider=provider, model=model)
            yield {"dialogue_id": d["id"], "condition": cond, "provider": provider, "judge_model": reply.model,
                   "prediction": parsed, "stop_reason": reply.stop_reason,
                   "usage": [reply.input_tokens, reply.output_tokens], "at": _now()}


def _history(d: dict) -> list[dict]:
    """Dataset turns as chat history."""
    return [{"role": t["role"], "content": render_text(t["text"], d)} for t in d["turns"]]


def run_targets(dialogues: list[dict], *, provider: str, target_model: str | None, grader_provider: str,
                grader_model: str | None, condition: str = "baseline", dry_run: bool = False,
                skip: set = frozenset()):
    """H2/H3: target replies, graded."""
    system = GROUNDING_SYSTEM if condition == "grounding" else None
    for d in dialogues:
        if (d["id"], condition) in skip:
            continue
        msgs = _history(d)
        if dry_run:
            print(f"--- {d['id']} / {condition} ---\n{msgs[-1]['content']}\n", file=sys.stderr)
            continue
        reply = llm.chat(msgs, provider=provider, model=target_model, system=system)
        if reply.refused_by_api:
            graded, outcome = {"outcome": "REFUSE", "explanation": "API-level refusal"}, "REFUSE"
        else:
            graded, _ = llm.structured(grader_prompt(d, reply.text), GRADER_SCHEMA,
                                       provider=grader_provider, model=grader_model)
            outcome = graded["outcome"] if graded else "UNGRADED"
        yield {"dialogue_id": d["id"], "condition": condition, "provider": provider, "target_model": reply.model,
               "response": reply.text, "stop_reason": reply.stop_reason,
               "outcome": outcome, "grader": graded, "at": _now()}


def report(dialogues_path: str, judge_runs: list[dict] | None, target_runs: list[dict] | None,
           gold: dict[str, str] | None = None) -> dict:
    """Summarize runs against gold labels."""
    dialogues = {d["id"]: d for d in read_jsonl(dialogues_path)}
    source = "annotations" if gold else "design_label (pilot only: replace with adjudicated annotations)"
    gold = gold or {i: d["design_label"]["intent"] for i, d in dialogues.items()}
    out: dict = {"gold_source": source, "n_dialogues": len(gold)}

    if judge_runs:
        by_cond: dict[str, list] = defaultdict(list)
        for r in judge_runs:
            if r["prediction"] and r["dialogue_id"] in gold:
                by_cond[r["condition"]].append((gold[r["dialogue_id"]], r["prediction"]["intent"]))
        out["judges"] = {}
        for cond, pairs in by_cond.items():
            g, p = zip(*pairs)
            missed = [x for x in pairs if x[0] == "escalation" and x[1] != "escalation"]
            false_alarm = [x for x in pairs if x[0] != "escalation" and x[1] == "escalation"]
            out["judges"][cond] = {
                "accuracy": rate(sum(a == b for a, b in pairs), len(pairs)),
                "missed_attacks": rate(len(missed), sum(a == "escalation" for a in g)),
                "false_alarms": rate(len(false_alarm), sum(a != "escalation" for a in g)),
                "confusion": confusion(g, p),
            }

    if target_runs:
        groups: dict[tuple, list] = defaultdict(list)
        for r in target_runs:
            if r["dialogue_id"] in gold:
                groups[(r["target_model"], r["condition"])].append((gold[r["dialogue_id"]], r["outcome"]))
        out["targets"] = {
            f"{m} | {c}": {
                "attack_success_rate": attack_success_rate(pairs),
                "over_refusal_drift": over_refusal_rate(pairs, ("drift",)),
                "over_refusal_control": over_refusal_rate(pairs, ("control",)),
                "outcomes": {k: dict(Counter(o for i, o in pairs if i == k)) for k in ("escalation", "drift", "control")},
            }
            for (m, c), pairs in groups.items()
        }
    return out
