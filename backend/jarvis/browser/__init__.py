"""Browser automation and Chrome extension triage modules for PROJECT J.A.R.V.I.S."""

from .chrome_cdp import ChromeTakeoverAgent
from .extension_bridge import ChromeExtensionBridge, TriageEngine

__all__ = ["ChromeExtensionBridge", "ChromeTakeoverAgent", "TriageEngine"]
