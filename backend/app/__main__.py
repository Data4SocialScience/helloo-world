"""Process entry point: `python -m app [--accept-queue-volume-reset]`.

Order (SR-24): validate every setting, then open the queue volume and take
the admission lock, then serve. Any failure exits nonzero before a request
is admitted. On a completed drain, the clean-shutdown marker is written last.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from app.core.config import ConfigError, load_settings
from app.core.log import log_event

EXIT_OK = 0
EXIT_USAGE = 64
EXIT_VOLUME_RESET = 73
EXIT_VOLUME_UNAVAILABLE = 74
EXIT_LOCK_HELD = 75
EXIT_CONFIG = 78


def main(argv: list[str] | None = None) -> int:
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

    import uvicorn

    from app.api import InFlight, create_app

    app = InFlight(create_app())
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=settings.bind_host,
            port=settings.port,
            timeout_graceful_shutdown=settings.drain_timeout_s,
            log_config=None,
            access_log=False,
            server_header=False,
            date_header=False,
        )
    )
    log_event("startup_complete", boot=volume.boot_number)
    try:
        server.run()
    except BaseException:
        # Bind failure, crash or interrupt: no clean-shutdown marker.
        volume.close()
        raise
    if server.started and app.count == 0:
        volume.mark_clean_shutdown()
        log_event("shutdown_clean", boot=volume.boot_number)
    else:
        log_event("shutdown_incomplete", "error", boot=volume.boot_number, in_flight=app.count)
    volume.close()
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
