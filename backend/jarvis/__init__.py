"""PROJECT J.A.R.V.I.S. — Python / FastAPI Backend Spine."""

from .config import SWARM_MODELS, Settings, get_settings
from .events import ConnectionManager, EventBus, EventType, JarvisEvent
from .state_machine import JarvisState, StateMachine

__version__ = "0.1.0"

__all__ = [
    "ConnectionManager",
    "EventBus",
    "EventType",
    "JarvisEvent",
    "JarvisState",
    "SWARM_MODELS",
    "Settings",
    "StateMachine",
    "get_settings",
    "__version__",
]
