# API operations runbook (T1)

Status: DRAFT, for the T1 pull request. Nothing is deployed. Covers the
queue-volume start-up only (SR-24 §2 volume layer; IR-07; F03-X19; SR-18).

The API is started as `python -m app` (the image's default command). Every
SR-24 setting must be set; a missing or invalid one stops the start with exit
78, naming the setting and the rule in the log, never the value.

## The disk must belong to the service user

The image runs as uid 10001 (`parvarish`). The host's disk is mounted over
the image's folder, which hides that folder and its owner, so the process
checks at every start that the mounted folder is **owned by uid 10001 and
writable by it**. If not, it exits 74 with `queue_volume_unavailable` and
reason `volume_not_owned_by_service_user` or `volume_not_writable`, before
it looks at anything on the disk, so it never asks for a reset on a disk it
cannot use. It never changes the owner itself.

Fix the disk's owner or permissions on the host, then deploy again. Whether
Render mounts its disks with an owner the service user can have is not yet
confirmed (problem report in the T1-13 pull request); this must be settled
before the first deploy.

## First deploy on a new disk, or after a disk is replaced

A process cannot tell a new disk from a replaced or wiped one, so both are
refused until an operator records the reset (F03-X19). Without that, the
first deploy exits 73 with `queue_volume_reset` and the host restarts it
again and again.

1. Deploy as usual. Check the log for `queue_volume_reset` and exit code 73.
   If the disk was replaced, unconfirmed safety-queue entries on the old disk
   are lost for good; record this, with the time, before going on.
2. Change the start command, once, to:

   ```text
   python -m app --accept-queue-volume-reset
   ```

   On Render this is the service's Docker Command (or `dockerCommand` in
   `render.yaml`). Deploy.
3. Check the log for `queue_volume_reset_accepted` (with `boot` 1) and then
   `startup_complete`.
4. **Remove the option at once**: set the start command back to
   `python -m app` and deploy again. The option is refused on an intact
   volume (exit 64, `queue_volume_reset_option_not_needed`), so it cannot be
   left in place to accept a later reset silently. Any restart while it is
   still set fails the same way until it is removed.

After a reset the boot counter restarts at 1 (problem report P7 in the T1
pull request; to be settled before T6).

## Log codes to know

| Code | Meaning | What to do |
|---|---|---|
| `startup_complete` | Settings valid, volume locked, port bound | Nothing |
| `unclean_restart` | The previous process did not finish its drain: it was killed, crashed, could not bind its port, or its drain timed out | Look at the previous process's last log lines. From T6, unconfirmed queue entries are replayed |
| `shutdown_clean` | Drain finished with no request in flight or cancelled; the clean-shutdown marker was written last | Nothing |
| `shutdown_incomplete` | The drain stopped with requests still in flight, or requests were cancelled when `P_DRAIN_TIMEOUT_S` ran out. No marker is written, so the next start logs `unclean_restart` | If it recurs, the host's stop delay or `P_DRAIN_TIMEOUT_S` is too short (proposal P4) |
| `admission_lock_held` | Another process holds `admission.lock` on the same disk (F03-AC45). Nothing was admitted or changed | Make sure only one instance runs (`numInstances: 1`) and that deploys stop the old instance first |
| `queue_volume_reset` | `admission.lock` or `boot_counter` is missing | See the section above |
| `queue_volume_unavailable` | The disk cannot be used. Nothing was admitted | Check `reason`. For `boot_counter_unreadable` or `boot_counter_invalid`, see below. For `not_a_directory`, `volume_not_owned_by_service_user`, `volume_not_writable`, `lock_file_unopenable`, `lock_failed` or `volume_write_failed`, check the mount, ownership and permissions on the host |
| `listen_failed` | The port could not be bound | Check `PORT` and `BIND_HOST`, and that nothing else uses the port |
| `usage_invalid` | An unknown or malformed command-line argument, including abbreviations, `-h` and `--help`. The argument is not logged | Use `python -m app`. Only for a reset, add the full `--accept-queue-volume-reset` option once |
| `startup_failed` | An unexpected error after the configuration check and before `startup_complete`. Only the exception type is logged (`exception`), never a traceback | Report it with the exception type and the boot number; it is a defect |
| `process_failed` | An unexpected error after `startup_complete`. No clean-shutdown marker is written, so the next start logs `unclean_restart` | As for `startup_failed` |
| `library_log` | A warning or error from uvicorn or starlette, as codes only (logger name, level, exception type) | Look at `logger` and `exception` |

### Boot counter failures

- `boot_counter_unreadable` means a permission or I/O error prevented the
  service from checking or reading the counter. Fix access or storage on the
  host, then retry normally. **Do not remove the counter or record a reset.**
  The next start needs the original counter to detect an unclean restart.
- `boot_counter_invalid` means the counter was read but was corrupt or
  oversized. It must hold a decimal number from 1 to 2^63 - 2 in at most
  32 bytes. Treat this as a replaced disk, record it, remove `boot_counter`
  and follow the reset steps above.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Drained and stopped |
| 64 | Usage: an unknown or malformed argument (`usage_invalid`), or `--accept-queue-volume-reset` given on an intact volume |
| 69 | The port could not be bound, or the app failed its own start-up |
| 70 | Unexpected error after the configuration check (`startup_failed` or `process_failed`) |
| 73 | Queue volume reset refused: the operator option is needed |
| 74 | Queue volume unusable (directory, ownership, permission, lock or I/O failure, unreadable, corrupt or oversized counter) |
| 75 | Admission lock held by another process |
| 78 | Configuration invalid |

Exit code 2, which Python's `argparse` uses for a usage error, is never
returned: usage errors are mapped to 64 and logged as `usage_invalid`
without the usage text. Every failure leaves only code records on stderr.
