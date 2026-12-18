"""Stage 2 auxiliary signal adapters: one interface, one adapter per source."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class SignalResult:
    source: str
    available: bool
    open_roles: int | None = None
    board_url: str | None = None
    api_url: str | None = None
    detail: str | None = None


class SignalAdapter(Protocol):
    name: str
    enabled: bool

    def detect(self, links: list[dict[str, str]]) -> str | None:
        """Return a board identifier if any link points at this source."""

    def open_roles(self, ident: str) -> SignalResult: ...
