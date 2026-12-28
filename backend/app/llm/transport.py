"""The provider layer: one request in, raw text out. There is no field for
tools, so a model can never be given any (TD section 5)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from app.llm.tasks import Call, Task


@dataclass(frozen=True)
class TransportRequest:
    call: Call
    tasks: tuple[Task, ...]
    # From the prompt files only.
    instructions: str = field(repr=False)
    # One JSON object holding parent text and stored fields (textcheck.pack_data).
    data: str = field(repr=False)
    # JSON Schema of the answer, built by code from the closed lists.
    output_schema: str = field(repr=False)


@dataclass(frozen=True)
class TransportResponse:
    # All hidden from repr: a provider can put free text in any of them.
    text: str = field(repr=False)
    tokens_in: int = field(repr=False)
    tokens_out: int = field(repr=False)
    request_id: str = field(repr=False)
    model_id: str = field(repr=False)
    model_version: str = field(repr=False)


class TransportError(Exception):
    """A provider or network error. Only `code` and `request_id` are ever kept;
    the message is dropped (SR-21)."""

    def __init__(
        self,
        code: str,
        *,
        request_id: str | None = None,
        retryable: bool = True,
        message: str = "",
    ) -> None:
        super().__init__(message or code)
        self.code = code
        self.request_id = request_id
        self.retryable = retryable


class Transport(Protocol):
    async def send(self, request: TransportRequest) -> TransportResponse: ...


class UnconfiguredTransport:
    """Used until a provider is chosen: every call is `unavailable`."""

    async def send(self, request: TransportRequest) -> TransportResponse:
        raise TransportError("unconfigured", retryable=False)
