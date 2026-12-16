"""Core exam automation, browser CDP, solvers, listening, submit, recording, and GDPT scoring."""

from .account_worker import (
    STATE_TRANSITIONS,
    AccountRegistry,
    AccountSession,
    AccountStopped,
    ThreadSupervisor,
)
from .browser import find_browser, find_free_port, is_browser_automation_supported, launch_isolated_browser
from .cdp import CDP, CDPTransportError, dispatch_mouse_click
from .recorder import MJPEGAVIWriter, record_loop
from .scoring import compute_account_score, score_question_entry

__all__ = [
    "AccountRegistry",
    "AccountSession",
    "AccountStopped",
    "CDP",
    "CDPTransportError",
    "MJPEGAVIWriter",
    "STATE_TRANSITIONS",
    "ThreadSupervisor",
    "compute_account_score",
    "dispatch_mouse_click",
    "find_browser",
    "find_free_port",
    "is_browser_automation_supported",
    "launch_isolated_browser",
    "record_loop",
    "score_question_entry",
]
