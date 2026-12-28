#!/usr/bin/env bash
# Smoke test of the production image built from backend/Dockerfile
# (independent T1 review, F4; IR-04; SR-24 section 2 volume layer).
#
# Usage, from the repository root, on Linux with Docker and passwordless sudo
# (a GitHub-hosted runner):
#   docker build -f backend/Dockerfile -t parvarish-api:ci .
#   bash backend/scripts/smoke_image.sh parvarish-api:ci
#
# Checks:
#   1. the test-hook package (with the fake sign-in), the tests and the dev
#      packages are absent; the approved runtime packages (decision F:
#      PyJWT with cryptography, httpx) are present;
#   2. the process starts as uid 10001 with the test configuration, answers
#      /api/health (and not the old /health), and drains cleanly on SIGTERM
#      (exit 0, shutdown_clean);
#   3. a queue volume the service user cannot write to, or does not own,
#      exits 74 with queue_volume_unavailable, with or without the reset
#      option, and its log is code records only (SR-21).
#
# The volumes are host folders bind-mounted over the image's path, as a
# host's disk is mounted: the image's own folder is hidden.

set -euo pipefail

IMAGE="${1:?usage: smoke_image.sh <image>}"
ENV_FILE="backend/tests/config/test.env"
SERVICE_UID=10001
MOUNT=/var/lib/parvarish/queue
WORK="$(mktemp -d)"
CONTAINER=""

fail() {
  echo "smoke: FAIL: $*" >&2
  exit 1
}

cleanup() {
  if [[ -n "$CONTAINER" ]]; then docker rm -f "$CONTAINER" >/dev/null 2>&1 || true; fi
  sudo rm -rf "$WORK"
}
trap cleanup EXIT

# Every non-empty line of stdin is a JSON log record with a code.
codes_only() {
  python3 -c '
import json, sys
for line in sys.stdin:
    if not line.strip():
        continue
    try:
        record = json.loads(line)
    except json.JSONDecodeError:
        sys.exit("not a log record: " + line[:200])
    if not isinstance(record, dict) or not isinstance(record.get("code"), str):
        sys.exit("not a log record: " + line[:200])
'
}

# Prints "yes" if stdin has a record with this code (and reason, if given).
has_record() {
  python3 -c '
import json, sys
code, reason = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else None)
for line in sys.stdin:
    try:
        r = json.loads(line)
    except json.JSONDecodeError:
        continue
    if r.get("code") == code and (reason is None or r.get("reason") == reason):
        print("yes")
        break
' "$@"
}

run_app() {
  # run_app <volume folder> [args...]: runs the image's process in the
  # foreground; prints its exit code, keeps its log in $WORK/last.log.
  local volume="$1"
  shift
  local code=0
  docker run --rm --env-file "$ENV_FILE" \
    -e QUEUE_VOLUME_PATH="$MOUNT" -e PORT=8000 -e BIND_HOST=0.0.0.0 \
    -v "$volume:$MOUNT" "$IMAGE" python -m app "$@" >"$WORK/last.log" 2>&1 || code=$?
  echo "$code"
}

echo "smoke: 1. test hooks, tests and dev packages are absent; runtime packages present"
docker run --rm --entrypoint python "$IMAGE" -c '
import importlib.metadata as md
import importlib.util
import pathlib
import site
import sys

modules = ["testhooks", "tests", "scripts", "pytest", "ruff", "mypy",
           "openapi_spec_validator"]
present = [m for m in modules if importlib.util.find_spec(m) is not None]
dists = {d.metadata["Name"].lower() for d in md.distributions()}
dev = {"pytest", "ruff", "mypy", "openapi-spec-validator"}
present += sorted(dists & dev)
for root in site.getsitepackages():
    for name in ("testhooks", "tests", "conftest.py"):
        if (pathlib.Path(root) / name).exists():
            present.append(str(pathlib.Path(root) / name))
app = importlib.util.find_spec("app")
if app is None or app.origin is None:
    sys.exit("the app package is missing")
for path in pathlib.Path(app.origin).parent.rglob("*"):
    if "test" in path.name.lower():
        present.append(str(path))
if present:
    sys.exit("present in the production image: " + ", ".join(present))
missing = [m for m in ("jwt", "cryptography", "httpx") if importlib.util.find_spec(m) is None]
if missing:
    sys.exit("runtime packages missing from the production image: " + ", ".join(missing))
' || fail "test-hook, test or dev code in the image, or a runtime package missing"

echo "smoke: 2. starts as uid $SERVICE_UID with the test configuration"
VOLUME="$WORK/queue"
mkdir -m 700 "$VOLUME"
sudo chown "$SERVICE_UID:$SERVICE_UID" "$VOLUME"
CONTAINER="$(docker run -d --env-file "$ENV_FILE" \
  -e QUEUE_VOLUME_PATH="$MOUNT" -e PORT=8000 -e BIND_HOST=0.0.0.0 \
  -v "$VOLUME:$MOUNT" -p 127.0.0.1:18000:8000 \
  "$IMAGE" python -m app --accept-queue-volume-reset)"
healthy=""
for _ in $(seq 1 60); do
  if [[ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER")" != "true" ]]; then break; fi
  if curl -fsS http://127.0.0.1:18000/api/health >/dev/null 2>&1; then
    healthy=yes
    break
  fi
  sleep 0.5
done
docker logs "$CONTAINER" >"$WORK/start.log" 2>&1
[[ -n "$healthy" ]] || { cat "$WORK/start.log" >&2; fail "the process never answered /api/health"; }
old="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18000/health || true)"
[[ "$old" == "404" ]] || fail "the old /health path answered $old, not 404"
uids="$(docker exec "$CONTAINER" sh -c 'grep "^Uid:" /proc/1/status')"
read -r _ real effective saved fs <<<"$uids"
for id in "$real" "$effective" "$saved" "$fs"; do
  [[ "$id" == "$SERVICE_UID" ]] || fail "process runs as '$uids', not uid $SERVICE_UID"
done
docker stop -t 30 "$CONTAINER" >/dev/null
code="$(docker inspect -f '{{.State.ExitCode}}' "$CONTAINER")"
docker logs "$CONTAINER" >"$WORK/stop.log" 2>&1
docker rm "$CONTAINER" >/dev/null
CONTAINER=""
codes_only <"$WORK/stop.log" || fail "the log has a line that is not a code record"
[[ "$code" == "0" ]] || { cat "$WORK/stop.log" >&2; fail "drain exited $code, not 0"; }
[[ "$(has_record startup_complete <"$WORK/stop.log")" == "yes" ]] || fail "no startup_complete"
[[ "$(has_record shutdown_clean <"$WORK/stop.log")" == "yes" ]] || fail "no shutdown_clean"
sudo test -f "$VOLUME/clean_shutdown" || fail "no clean-shutdown marker on the volume"

echo "smoke: 3. an unwritable or foreign queue volume exits 74"
# Owned by the runner's user, not the service user (a disk mounted with
# its own owner); then owned by the service user but read-only.
FOREIGN="$WORK/foreign"
mkdir -m 755 "$FOREIGN"
READONLY="$WORK/readonly"
mkdir -m 500 "$READONLY"
sudo chown "$SERVICE_UID:$SERVICE_UID" "$READONLY"
for volume in "$FOREIGN" "$READONLY"; do
  if [[ "$volume" == "$FOREIGN" ]]; then
    reason=volume_not_owned_by_service_user
  else
    reason=volume_not_writable
  fi
  for option in "" "--accept-queue-volume-reset"; do
    # shellcheck disable=SC2086 # an empty option is no argument
    code="$(run_app "$volume" $option)"
    label="$(basename "$volume") ${option:-(no option)}"
    codes_only <"$WORK/last.log" || fail "$label: a log line is not a code record"
    [[ "$code" == "74" ]] || { cat "$WORK/last.log" >&2; fail "$label: exit $code, not 74"; }
    [[ "$(has_record queue_volume_unavailable "$reason" <"$WORK/last.log")" == "yes" ]] \
      || fail "$label: no queue_volume_unavailable with reason $reason"
    [[ "$(has_record startup_refused queue_volume_unavailable <"$WORK/last.log")" == "yes" ]] \
      || fail "$label: no startup_refused"
    [[ -z "$(sudo ls -A "$volume")" ]] || fail "$label: the refused start wrote to the volume"
  done
done

echo "smoke: all checks passed"
