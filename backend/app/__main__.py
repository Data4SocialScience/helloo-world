"""Process entry point: `python -m app [--accept-queue-volume-reset]`.

Order (SR-24): validate every setting, then open the queue volume and take
the admission lock, then bind the port and serve. Any failure exits nonzero
before a request is admitted; `startup_complete` is logged only once the port
is bound. On a drain (SIGTERM), `run()` returns normally and the
clean-shutdown marker is written last, only if the drain completed with
nothing cancelled (IR-07).

Every failure leaves only code records on stderr (SR-21): a usage error
does not print argparse's usage text, and an unexpected error after the
configuration check is logged as its exception type, never a traceback
(independent T1 review, F7).

Exit codes (backend/OPERATIONS.md):
  0   drained and stopped
  64  usage: an unknown or malformed argument (argparse's own exit code 2 is
      never used), or the reset option given on an intact volume
  69  the port could not be bound (or the app failed its start-up)
  70  unexpected error after the configuration check
  73  queue volume reset refused: the operator option is needed
  74  queue volume unusable
  75  admission lock held by another process
  78  configuration invalid, or content that may not be served with
      ALLOW_PLACEHOLDERS off (SR-18)
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import NoReturn

from app.core.config import ConfigError, Settings, load_settings
from app.core.log import log_event, route_library_logs

EXIT_OK = 0
EXIT_USAGE = 64
EXIT_UNAVAILABLE = 69
EXIT_SOFTWARE = 70
EXIT_VOLUME_RESET = 73
EXIT_VOLUME_UNAVAILABLE = 74
EXIT_LOCK_HELD = 75
EXIT_CONFIG = 78


class _UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    """argparse prints its usage text, which repeats the arguments, and exits
    2. Raise instead, so main() logs a code and exits 64."""

    def error(self, message: str) -> NoReturn:
        raise _UsageError()


class _Progress:
    """Whether start-up completed, for the code of an unexpected error."""

    started = False


def main(argv: list[str] | None = None) -> int:
    route_library_logs()
    # F03-X19 requires the full reset option. Keep all usage errors code-only (SR-21).
    parser = _Parser(prog="python -m app", allow_abbrev=False, add_help=False)
    parser.add_argument("--accept-queue-volume-reset", action="store_true")
    try:
        args = parser.parse_args(argv)
    except _UsageError:
        log_event("usage_invalid", "error")
        log_event("startup_refused", "error", reason="usage_invalid")
        return EXIT_USAGE

    try:
        settings = load_settings(os.environ)
    except ConfigError as error:
        for problem in error.problems:
            log_event(
                "config_invalid",
                "error",
                setting=problem.setting,
                kind=problem.kind,
                rule=problem.rule,
            )
        log_event("startup_refused", "error", reason="config_invalid")
        return EXIT_CONFIG
    except Exception as error:  # noqa: BLE001 - a traceback could print a setting value
        log_event("config_check_failed", "error", exception=type(error).__name__)
        log_event("startup_refused", "error", reason="config_invalid")
        return EXIT_CONFIG

    # SR-18: placeholder or unapproved content stops the start with
    # ALLOW_PLACEHOLDERS off, before the queue volume is touched.
    from app.consent import bundle_problems

    problems = bundle_problems(allow_placeholders=settings.allow_placeholders)
    if problems:
        for asset, rule in problems:
            log_event("content_refused", "error", asset=asset, rule=rule)
        log_event("startup_refused", "error", reason="content_refused")
        return EXIT_CONFIG

    progress = _Progress()
    try:
        return _run(settings, args.accept_queue_volume_reset, progress)
    except Exception as error:  # noqa: BLE001 - a traceback could print free text
        if progress.started:
            log_event("process_failed", "error", exception=type(error).__name__)
        else:
            log_event("startup_failed", "error", exception=type(error).__name__)
            log_event("startup_refused", "error", reason="startup_failed")
        return EXIT_SOFTWARE


def _run(settings: Settings, accept_reset: bool, progress: _Progress) -> int:
    """Everything after the configuration check. An exception escaping here is
    logged by main() as a code; exits are returned as codes."""
    # Imported only after validation: the volume layer needs fcntl (Linux).
    from app.core.volume import (
        AdmissionLockHeld,
        QueueVolume,
        ResetOptionNotNeeded,
        VolumeResetRefused,
        VolumeUnavailable,
    )

    try:
        volume = QueueVolume.open(Path(settings.queue_volume_path), accept_reset=accept_reset)
    except VolumeResetRefused as error:
        log_event("queue_volume_reset", "error", missing=",".join(error.missing))
        log_event("startup_refused", "error", reason="queue_volume_reset")
        return EXIT_VOLUME_RESET
    except ResetOptionNotNeeded:
        log_event("queue_volume_reset_option_not_needed", "error")
        log_event("startup_refused", "error", reason="reset_option_not_needed")
        return EXIT_USAGE
    except AdmissionLockHeld:
        log_event("admission_lock_held", "error")
        log_event("startup_refused", "error", reason="admission_lock_held")
        return EXIT_LOCK_HELD
    except VolumeUnavailable as error:
        log_event("queue_volume_unavailable", "error", reason=error.reason)
        log_event("startup_refused", "error", reason="queue_volume_unavailable")
        return EXIT_VOLUME_UNAVAILABLE

    if volume.reset_accepted:
        log_event("queue_volume_reset_accepted", "warning", boot=volume.boot_number)
    if volume.unclean_restart:
        log_event("unclean_restart", "error", boot=volume.boot_number)

    def on_started() -> None:
        progress.started = True
        log_event("startup_complete", boot=volume.boot_number)

    try:
        from app.api import InFlight, create_app
        from app.db import Database
        from app.server import build_server, drain_completed
        from app.services import Services

        staff_url = os.environ.get("STAFF_DATABASE_URL")
        staff_database = (
            Database(staff_url)
            if staff_url and staff_url.strip() and staff_url != settings.app_database_url
            else None
        )
        app = InFlight(create_app(Services.from_settings(settings, staff_database=staff_database)))
        server = build_server(
            app,
            host=settings.bind_host,
            port=settings.port,
            drain_timeout_s=settings.drain_timeout_s,
            on_started=on_started,
        )
    except BaseException:
        # No clean-shutdown marker; main() logs the error as a code.
        volume.close()
        raise

    try:
        server.run()
    except SystemExit:
        # uvicorn exits this way before serving when it cannot bind the port
        # (or the app's start-up fails). No clean-shutdown marker.
        volume.close()
        if server.started:
            raise
        log_event("listen_failed", "error", boot=volume.boot_number)
        log_event("startup_refused", "error", reason="listen_failed")
        return EXIT_UNAVAILABLE
    except BaseException:
        # Crash or forced interrupt: no clean-shutdown marker.
        volume.close()
        raise

    if drain_completed(server.started, server.force_exit, app):
        volume.mark_clean_shutdown()
        log_event("shutdown_clean", boot=volume.boot_number)
    else:
        log_event(
            "shutdown_incomplete",
            "error",
            boot=volume.boot_number,
            in_flight=app.count,
            cancelled=app.cancelled,
        )
    volume.close()
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
