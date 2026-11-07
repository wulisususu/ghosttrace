# SPDX-License-Identifier: Apache-2.0
# Provenance: original
"""Composition root: concrete adapters for the domain ports.

Everything is constructed lazily from ``Settings`` and can be replaced in tests
via ``set_container``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ghosttrace.config import get_settings
from ghosttrace.ingestion.service import IngestionService


@dataclass
class Container:
    ingestion: IngestionService = field(default_factory=IngestionService)
    extras: dict[str, Any] = field(default_factory=dict)

    def get(self, name: str) -> Any:
        if name not in self.extras:
            factory = _FACTORIES.get(name)
            if factory is None:
                raise KeyError(name)
            self.extras[name] = factory(self)
        return self.extras[name]


_FACTORIES: dict[str, Any] = {}
_container: Container | None = None


def register_factory(name: str, factory: Any) -> None:
    _FACTORIES[name] = factory


def get_container() -> Container:
    global _container
    if _container is None:
        _container = build_container()
    return _container


def set_container(container: Container | None) -> None:
    global _container
    _container = container


def build_container() -> Container:
    get_settings()
    container = Container()
    # Late imports keep module dependencies one-directional.
    from ghosttrace import composition

    composition.configure(container)
    return container
