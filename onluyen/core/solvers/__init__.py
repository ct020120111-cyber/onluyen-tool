"""Question solver registry (MCQ, True/False, Essay/Rewrite, WrongAnswerPlanner)."""

from .base import QuestionSolver, SolveResult
from .essay import EssaySolver
from .mcq import MCQSolver, physical_click_and_verify
from .truefalse import TrueFalseSolver, tf_click_and_verify
from .wrong_answer import WrongAnswerPlanner, flip_tf_mapping, pick_wrong_mcq_letter

__all__ = [
    "EssaySolver",
    "MCQSolver",
    "QuestionSolver",
    "SolveResult",
    "TrueFalseSolver",
    "WrongAnswerPlanner",
    "flip_tf_mapping",
    "physical_click_and_verify",
    "pick_wrong_mcq_letter",
    "tf_click_and_verify",
]
