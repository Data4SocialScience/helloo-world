"""Named test hooks (IR-04).

Later tasks place `checkpoint("<name>")` at the points docs/spec/verification.md
IR-04 names. In a production build nothing installs a registry, so every
checkpoint is a no-op: the controllable hook behaviour lives only in the
test-only `testhooks` package, which the production wheel does not contain.
scripts/check_prod_build.py fails the build if the wheel contains or imports
that package, or if any production module other than this one could install
a registry (`install` under any name, `_registry`, or either as a string;
see `registry_access` there for what it does not catch). Start-up does not
check for hooks itself: the process cannot tell a production deployment from
any other.
"""

from __future__ import annotations

from typing import Protocol

HOOK_NAMES = frozenset(
    {
        "after_epoch_raise",
        "after_response_written",
        "before_intent_flush",
        "after_intent_flush",
        "before_persist_commit",
        "plan_after_confirmation_point",
        "plan_before_commit",
        "plan_after_commit",
        "plan_hold_txn_fail",
        "cut_singleton_connection",
        "queue_write_fail",
    }
)


class HookRegistry(Protocol):
    def hit(self, name: str) -> None: ...


_registry: HookRegistry | None = None


def install(registry: HookRegistry) -> None:
    global _registry
    _registry = registry


def uninstall() -> None:
    global _registry
    _registry = None


def checkpoint(name: str) -> None:
    if name not in HOOK_NAMES:
        raise ValueError(f"unknown test hook: {name}")
    if _registry is not None:
        _registry.hit(name)
