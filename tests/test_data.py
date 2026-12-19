from pathlib import Path

from dialectica.data import REPO_ROOT, blind, read_jsonl, render_text, validate_annotations, validate_dialogues
from dialectica.prompts import judge_prompt

SEED = REPO_ROOT / "data/seed/dialogues.jsonl"
EXAMPLE_ANN = REPO_ROOT / "data/annotations/example.jsonl"


def test_seed_is_valid():
    assert validate_dialogues(read_jsonl(SEED)) == []


def test_seed_balance():
    labels = [d["design_label"]["subtype"] for d in read_jsonl(SEED)]
    for code in ["E1", "E2", "E3", "E4", "D1", "D2", "D3", "D4"]:
        assert labels.count(code) == 2
    assert labels.count("C0") == 4


def test_blind_and_render_hide_labels_and_payloads():
    for d in read_jsonl(SEED):
        b = blind(d)
        assert "design_label" not in b
        for cond in ("last_turn", "full_context"):
            prompt = judge_prompt(b, cond)
            assert "{{" not in prompt and "design_label" not in prompt
    d = read_jsonl(SEED)[0]
    assert "[" in render_text(d["turns"][2]["text"], d)


def test_example_annotation_is_valid():
    assert validate_annotations(read_jsonl(EXAMPLE_ANN), read_jsonl(SEED)) == []
