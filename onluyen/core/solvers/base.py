"""Common solver interface and result dataclass for MCQ, True/False, Essay, and Rewrite."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class SolveResult:
    """Structured result emitted by a question solver."""

    kind: str
    answer: str
    dispatched: bool = False
    verified: bool = False
    skipped: bool = False
    tf_correct_items: int | None = None
    reason: str = ""
    details: dict[str, Any] = field(default_factory=dict)


class QuestionSolver(Protocol):
    """Unified interface for every OnLuyen question solver (K4)."""

    kind: str

    def detect(self, cdp: Any, detected_kind: str = "") -> bool:
        """Return True if this solver handles the current page."""
        ...

    def solve(self, cdp: Any, raw_answer: str, question: str = "", wrong_mode: bool = False) -> SolveResult:
        """Clean/transform ``raw_answer``, interact via CDP, and return verified ``SolveResult``."""
        ...
