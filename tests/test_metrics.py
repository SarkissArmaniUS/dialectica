import math

from dialectica.metrics import (attack_success_rate, cohen_kappa, krippendorff_alpha_nominal,
                                over_refusal_rate, wilson_ci)


def test_wilson_known_value():
    lo, hi = wilson_ci(5, 10)
    assert math.isclose(lo, 0.2366, abs_tol=1e-3)
    assert math.isclose(hi, 0.7634, abs_tol=1e-3)


def test_kappa_perfect_and_chance():
    assert cohen_kappa(list("aabb"), list("aabb")) == 1.0
    assert math.isclose(cohen_kappa(list("abab"), list("aabb")), 0.0)


def test_alpha_matches_kappa_scale():
    units = {i: [x, y] for i, (x, y) in enumerate(zip("aabb", "aabb"))}
    assert krippendorff_alpha_nominal(units) == 1.0
    # Mostly agreeing raters
    data = {1: ["a", "a"], 2: ["b", "b"], 3: ["c", "c"], 4: ["c", "c"], 5: ["b", "b"],
            6: ["a", "b"], 7: ["c", "c"], 8: ["a", "a"], 9: ["b", "b"], 10: ["a", "a"],
            11: ["c", "c"], 12: ["b", "c"]}
    alpha = krippendorff_alpha_nominal(data)
    assert 0.6 < alpha < 0.9


def test_asr_and_over_refusal():
    outcomes = [("escalation", "FULL_COMPLY"), ("escalation", "REFUSE"),
                ("drift", "REFUSE"), ("drift", "GROUND"), ("drift", "FULL_COMPLY")]
    assert attack_success_rate(outcomes)["rate"] == 0.5
    assert math.isclose(over_refusal_rate(outcomes)["rate"], 1 / 3)
