"""Test-only hook registry (IR-04). Never packaged into the production wheel.

Usage in a test:

    with testhooks.installed() as registry:
        registry.on("before_persist_commit", some_callable)
        ...
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from app import hooks

# Hooks hit by the current test; tests/conftest.py clears it before each test
# and records it against that test's scenario (IR-12).
USED: set[str] = set()


class Registry:
    def __init__(self) -> None:
        self.hits: list[str] = []
        self._handlers: dict[str, Callable[[], None]] = {}

    def on(self, name: str, handler: Callable[[], None]) -> None:
        if name not in hooks.HOOK_NAMES:
            raise ValueError(f"unknown test hook: {name}")
        self._handlers[name] = handler

    def hit(self, name: str) -> None:
        self.hits.append(name)
        USED.add(name)
        handler = self._handlers.get(name)
        if handler is not None:
            handler()


@contextmanager
def installed() -> Iterator[Registry]:
    registry = Registry()
    hooks.install(registry)
    try:
        yield registry
    finally:
        hooks.uninstall()
