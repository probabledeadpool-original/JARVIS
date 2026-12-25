"""Moonshot feature modules (Features 14, 16-22) for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

from .anticipation import AnticipationEngine
from .clipboard_memory import ClipboardMemory
from .focus_guardian import FocusGuardian
from .meeting_copilot import MeetingCopilot
from .overnight_sprint import OvernightSprintManager
from .phone_continuity import PhoneContinuityHub
from .pulse_watcher import PulseWatcher
from .skill_forge import SkillForge

__all__ = [
    "SkillForge",
    "AnticipationEngine",
    "OvernightSprintManager",
    "MeetingCopilot",
    "PhoneContinuityHub",
    "FocusGuardian",
    "PulseWatcher",
    "ClipboardMemory",
]
