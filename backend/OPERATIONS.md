# API operations runbook (T1)

Status: DRAFT, for the T1 pull request. Nothing is deployed. Covers the
queue-volume start-up only (SR-24 §2 volume layer; IR-07; F03-X19; SR-18).

The API is started as `python -m app` (the image's default command). Every
SR-24 setting must be set; a missing or invalid one stops the start with exit
78, naming the setting and the rule in the log, never the value.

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
| `listen_failed` | The port could not be bound | Check `PORT` and `BIND_HOST`, and that nothing else uses the port |
| `library_log` | A warning or error from uvicorn or starlette, as codes only (logger name, level, exception type) | Look at `logger` and `exception` |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Drained and stopped |
| 64 | `--accept-queue-volume-reset` given on an intact volume |
| 69 | The port could not be bound, or the app failed its own start-up |
| 73 | Queue volume reset refused: the operator option is needed |
| 74 | Queue volume unusable (not a directory, unreadable counter, write failure) |
| 75 | Admission lock held by another process |
| 78 | Configuration invalid |
