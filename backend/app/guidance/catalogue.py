"""Immutable synthetic author metadata and one scoped incident read.

The provider joins retained records under family scope. history includes ALL
automatic offers for this incident across children, including open prompts
and corrections, never urgent prompts. Sequences use the same server clock.
"""

from dataclasses import dataclass

from .types import Request


@dataclass(frozen=True, repr=False)
class Entry:
    version: str
    digest: bytes
    intent: str
    event: str
    title: str
    examples: tuple[str, ...]
    step: str
    variant: str = "general"
    satisfies: frozenset[str] = frozenset()
    situation: str = ""


@dataclass(frozen=True, repr=False)
class Asked:
    child: str
    fact: str
    version: str
    outcome: str
    answered_at: int | None = None


@dataclass(frozen=True, repr=False)
class Question:
    fact: str
    version: str
    text: str
    purpose: str
    options: tuple[str, ...]

    @property
    def display(self) -> str:
        return "\n".join((self.text, self.purpose, *self.options, "Skip"))


@dataclass(frozen=True, repr=False)
class Scene:
    scope: Request
    span: str
    event: str
    entries: tuple[Entry, ...]
    questions: tuple[Question, ...]
    history: tuple[Asked, ...]
    latest_words_at: int
    failed: frozenset[tuple[str, str]] = frozenset()
    constraints: frozenset[str] = frozenset()
    general_question: Question | None = None
    situation: str = ""

    def permits(self, entry: Entry, intent: str) -> bool:
        return (
            bool(entry.step.strip())
            and entry.intent == intent
            and (not entry.situation or entry.situation == self.situation)
            and (entry.step, entry.variant) not in self.failed
            and self.constraints <= entry.satisfies
        )

    def clarification(self, held: list[tuple[str, str]]) -> Question | None:
        """One immediate unlock, most versions first. No pooling revisions."""
        if len(self.history) >= 2:
            return None
        if not held:
            return None if self.history else self.general_question
        if self.history:
            first = self.history[0]
            if (
                first.outcome != "answered"
                or first.child != self.scope.child
                or first.answered_at is None
                or first.answered_at >= self.latest_words_at
            ):
                return None
            held = [key for key in held if key == (first.fact, first.version)]
        if not held:
            return None
        key = min(set(held), key=lambda k: (-held.count(k), k))
        matches = [q for q in self.questions if (q.fact, q.version) == key]
        if len(matches) != 1:
            raise ValueError("registry")
        return matches[0]
