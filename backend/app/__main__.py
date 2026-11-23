"""Process entry point: `python -m app [--accept-queue-volume-reset]`.

Order (SR-24): validate every setting, then open the queue volume and take
the admission lock, then bind the port and serve. Any failure exits nonzero
before a request is admitted; `startup_complete` is logged only once the port
is bound. On a drain (SIGTERM), `run()` returns normally and the
clean-shutdown marker is written last, only if the drain completed with
nothing cancelled (IR-07).

Exit codes (backend/OPERATIONS.md):
  0   drained and stopped
  64  usage: the reset option given on an intact volume
  69  the port could not be bound (or the app failed its start-up)
  73  queue volume reset refused: the operator option is needed
  74  queue volume unusable
  75  admission lock held by another process
  78  configuration invalid
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from app.core.config import ConfigError, load_settings
from app.core.log import log_event, route_library_logs

EXIT_OK = 0
EXIT_USAGE = 64
EXIT_UNAVAILABLE = 69
EXIT_VOLUME_RESET = 73
EXIT_VOLUME_UNAVAILABLE = 74
EXIT_LOCK_HELD = 75
EXIT_CONFIG = 78


def main(argv: list[str] | None = None) -> int:
    route_library_logs()
    parser = argparse.ArgumentParser(prog="python -m app")
    parser.add_argument(
        "--accept-queue-volume-reset",
        action="store_true",
        help="Record that the queue volume was replaced or is new (F03-X19). "
        "Unconfirmed entries on a lost volume are a permanent loss.",
    )
    args = parser.parse_args(argv)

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

    # Imported only after validation: the volume layer needs fcntl (Linux).
    from app.core.volume import (
        AdmissionLockHeld,
        QueueVolume,
        ResetOptionNotNeeded,
        VolumeResetRefused,
        VolumeUnavailable,
    )

    try:
        volume = QueueVolume.open(
            Path(settings.queue_volume_path), accept_reset=args.accept_queue_volume_reset
        )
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

    from app.api import InFlight, create_app
    from app.server import build_server, drain_completed

    app = InFlight(create_app())
    server = build_server(
        app,
        host=settings.bind_host,
        port=settings.port,
        drain_timeout_s=settings.drain_timeout_s,
        on_started=lambda: log_event("startup_complete", boot=volume.boot_number),
    )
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
