"""Shared helpers for backend tests. Synthetic data only."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
TEST_ENV = BACKEND / "tests" / "config" / "test.env"
CONTRACT = REPO / "api" / "openapi.yaml"

# Exit codes the process uses (app/__main__.py).
EXIT_USAGE = 64
EXIT_UNAVAILABLE = 69
EXIT_SOFTWARE = 70
EXIT_VOLUME_UNAVAILABLE = 74
EXIT_VOLUME_RESET = 73
EXIT_LOCK_HELD = 75
EXIT_CONFIG = 78


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def base_env(queue_path: Path, port: int | None = None) -> dict[str, str]:
    env = read_env_file(TEST_ENV)
    env["QUEUE_VOLUME_PATH"] = str(queue_path)
    env["PORT"] = str(port if port is not None else free_port())
    env["BIND_HOST"] = "127.0.0.1"
    return env


def process_env(settings: dict[str, str | None]) -> dict[str, str]:
    """OS environment without any inherited setting, plus the given settings.

    A value of None leaves the setting out (the "missing" case).
    """
    known = set(read_env_file(TEST_ENV)) | {"QUEUE_VOLUME_PATH", "PORT", "BIND_HOST"}
    env = {k: v for k, v in os.environ.items() if not k.startswith("P_") and k not in known}
    for key, value in settings.items():
        if value is not None:
            env[key] = value
    return env


def log_events(stderr: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line in stderr.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return events


def assert_codes_only(stderr: str) -> list[dict[str, Any]]:
    """Every non-empty stderr line is one JSON log record with a code (SR-21):
    no traceback, usage text or other free text. Returns the records."""
    records: list[dict[str, Any]] = []
    for line in stderr.splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            raise AssertionError(f"not a log record: {line[:200]!r}") from None
        assert isinstance(record, dict) and isinstance(record.get("code"), str), line
        records.append(record)
    return records


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        return s.connect_ex(("127.0.0.1", port)) == 0


def run_to_exit(
    settings: dict[str, str | None], args: list[str] | None = None, timeout: float = 30
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "app", *(args or [])],
        cwd=BACKEND,
        env=process_env(settings),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        check=False,
    )


@dataclass
class AppProcess:
    """A started `python -m app` process whose stderr goes to a file."""

    settings: dict[str, str]
    log_path: Path
    args: list[str] = field(default_factory=list)
    proc: subprocess.Popen[bytes] | None = None

    @property
    def port(self) -> int:
        return int(self.settings["PORT"])

    def start(self) -> AppProcess:
        self._log = self.log_path.open("wb")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "app", *self.args],
            cwd=BACKEND,
            env=process_env(dict(self.settings)),
            stdout=subprocess.DEVNULL,
            stderr=self._log,
        )
        return self

    def wait_healthy_or_exit(self, timeout: float = 20) -> bool:
        """True once /api/health answers 200; False if the process exited first."""
        assert self.proc is not None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                return False
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{self.port}/api/health", timeout=0.5
                ) as resp:
                    if resp.status == 200:
                        return True
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                pass
            time.sleep(0.1)
        raise TimeoutError("process neither became healthy nor exited")

    def wait_exit(self, timeout: float = 30) -> int:
        assert self.proc is not None
        code = self.proc.wait(timeout=timeout)
        self._log.close()
        return code

    def terminate(self, timeout: float = 30) -> int:
        """SIGTERM: the drain path."""
        assert self.proc is not None
        self.proc.terminate()
        return self.wait_exit(timeout)

    def kill(self) -> int:
        """SIGKILL: no drain, no clean-shutdown marker."""
        assert self.proc is not None
        self.proc.kill()
        return self.wait_exit()

    def events(self) -> list[dict[str, Any]]:
        return log_events(self.log_path.read_text(encoding="utf-8", errors="replace"))

    def codes(self) -> list[str]:
        return [str(e.get("code")) for e in self.events()]
