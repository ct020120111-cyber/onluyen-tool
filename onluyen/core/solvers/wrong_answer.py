"""Controlled intentional wrong-answer mode for practice throttling."""

from __future__ import annotations

import random

from ...ai.filters import flip_truefalse


def pick_wrong_mcq_letter(correct_letter: str, rng: random.Random | None = None) -> str:
    """Choose a valid A-D letter deterministically distinct from ``correct_letter``."""
    r = rng or random
    choices = [ch for ch in ("A", "B", "C", "D") if ch != str(correct_letter or "").upper()]
    return r.choice(choices)


def flip_tf_mapping(pairs: dict[str, str], wrong_count: int = 4) -> dict[str, str]:
    """Flip ``wrong_count`` True/False statements to intentionally produce partial/zero credit."""
    out = dict(pairs)
    keys = [k for k in ("a", "b", "c", "d") if k in out]
    for k in keys[: max(1, int(wrong_count))]:
        out[k] = flip_truefalse(out[k])
    return out


class WrongAnswerPlanner:
    """Quota tracker deciding which questions in a run receive intentional wrong answers."""

    def __init__(self, enabled: bool = False, count: int = 0) -> None:
        self.enabled = bool(enabled) and int(count or 0) > 0
        self.remaining = max(0, int(count or 0)) if self.enabled else 0

    def should_fail_next(self) -> bool:
        if not self.enabled or self.remaining <= 0:
            return False
        self.remaining -= 1
        return True
