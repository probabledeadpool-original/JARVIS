"""Windows 11 OS navigation and control package for PROJECT J.A.R.V.I.S."""

from .intent_router import OSActionResult, OSIntent
from .service import OSControlService

__all__ = ["OSControlService", "OSIntent", "OSActionResult"]
