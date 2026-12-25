"""External API connectors and unified ConnectorHub for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import inspect
from typing import Any

import httpx

from ..config import Settings, get_settings
from ..events import EventBus
from .phone_push import PhonePushConnector

try:  # pragma: no cover - optional sibling connector
    from .search_ai import SearchKnowledgeConnector as SearchConnector
except ImportError:
    try:
        from .search import SearchConnector  # type: ignore[no-redef]
    except ImportError:
        SearchConnector = None  # type: ignore[assignment,misc]

try:  # pragma: no cover - optional sibling connector
    from .productivity_comms import ProductivityCommsConnector as ProductivityConnector
except ImportError:
    try:
        from .productivity import ProductivityConnector  # type: ignore[no-redef]
    except ImportError:
        ProductivityConnector = None  # type: ignore[assignment,misc]

try:  # pragma: no cover - optional sibling connector
    from .markets_news import MarketsNewsConnector as MarketsConnector
except ImportError:
    try:
        from .markets import MarketsConnector  # type: ignore[no-redef]
    except ImportError:
        MarketsConnector = None  # type: ignore[assignment,misc]


def _build_optional_connector(
    cls: Any,
    settings: Settings,
    event_bus: EventBus | None,
    client: httpx.AsyncClient | None,
) -> Any:
    """Instantiate an optional sibling connector with compatible keyword args."""
    if cls is None:
        return None
    try:
        sig = inspect.signature(cls.__init__)
        params = sig.parameters
        kwargs: dict[str, Any] = {}
        if "settings" in params:
            kwargs["settings"] = settings
        if "event_bus" in params:
            kwargs["event_bus"] = event_bus
        if "client" in params and client is not None:
            kwargs["client"] = client
        return cls(**kwargs)
    except Exception:
        return cls()


class ConnectorHub:
    """Aggregates search, productivity, markets, and phone_push connectors."""

    def __init__(
        self,
        settings: Settings | None = None,
        event_bus: EventBus | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.event_bus = event_bus
        self.search = _build_optional_connector(
            SearchConnector, self.settings, self.event_bus, client
        )
        self.productivity = _build_optional_connector(
            ProductivityConnector, self.settings, self.event_bus, client
        )
        self.markets = _build_optional_connector(
            MarketsConnector, self.settings, self.event_bus, client
        )
        self.phone_push = PhonePushConnector(
            settings=self.settings,
            event_bus=self.event_bus,
            client=client,
        )

    async def status(self) -> dict[str, Any]:
        """Return availability and readiness status for all connectors."""
        result: dict[str, Any] = {}
        for name, connector in (
            ("search", self.search),
            ("productivity", self.productivity),
            ("markets", self.markets),
            ("phone_push", self.phone_push),
        ):
            if connector is None:
                result[name] = {"available": False}
                continue
            status_fn = getattr(connector, "status", None)
            if callable(status_fn):
                val = status_fn()
                if inspect.isawaitable(val):
                    val = await val
                result[name] = (
                    {"available": True, **val}
                    if isinstance(val, dict)
                    else {"available": True, "status": val}
                )
            else:
                result[name] = {"available": True}
        return result

    async def aclose(self) -> None:
        """Close all underlying HTTP clients held by active connectors."""
        for connector in (
            self.search,
            self.productivity,
            self.markets,
            self.phone_push,
        ):
            if connector is None:
                continue
            close_fn = getattr(connector, "aclose", None)
            if callable(close_fn):
                res = close_fn()
                if inspect.isawaitable(res):
                    await res


__all__ = [
    "ConnectorHub",
    "PhonePushConnector",
    "SearchConnector",
    "ProductivityConnector",
    "MarketsConnector",
]
