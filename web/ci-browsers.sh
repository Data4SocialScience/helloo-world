#!/usr/bin/env bash
# GitHub-hosted Linux runners only. Microsoft Playwright (Apache-2.0):
# https://github.com/microsoft/playwright/blob/v1.66.1/utils/docker/Dockerfile.noble
# The bundled browsers and Ubuntu packages retain their own licences.
set -euo pipefail
cd "$(dirname "$0")"

version=1.66.1
image="mcr.microsoft.com/playwright:v${version}-noble@sha256:6e51ecafc37cbc4a35e851b5610767561f89e7f0de7d2e91032b74a24f854199"
installed=$(node -p 'require("playwright-core/package.json").version')
if [[ "$installed" != "$version" ]]; then
  echo "::error::Playwright $installed needs a matching browser image. Update the version and digest in web/ci-browsers.sh."
  exit 1
fi

echo "Pulling Playwright $version with Chromium, WebKit and their system libraries"
timeout --kill-after=5s 120s docker pull "$image" || {
  status=$?
  if [[ $status == 124 || $status == 137 ]]; then
    echo "::error::Playwright image pull exceeded 120 seconds. Browser tests have not started."
  else
    echo "::error::Playwright image pull failed (exit $status). See Docker output above."
  fi
  exit "$status"
}

# Keep Node, Vite, Python and the database on the runner. Only the browsers
# run in Docker. Host networking lets them reach the loopback-only test apps.
# The server exits on stdin close, so keep stdin open for the life of the job.
endpoint=ws://127.0.0.1:3000/
container=$(docker run --pull=never --detach --interactive --rm --init \
  --network host --shm-size=1g --user pwuser \
  --mount "type=bind,src=$PWD/node_modules/playwright-core,dst=/driver,readonly" \
  "$image" node /driver/cli.js run-server --host 127.0.0.1 --port 3000)
for _ in {1..15}; do
  logs=$(docker logs "$container" 2>&1) || break
  if [[ "$logs" == *"Listening on $endpoint"* ]]; then
    echo "PW_TEST_CONNECT_WS_ENDPOINT=$endpoint" >> "$GITHUB_ENV"
    echo "Playwright $version is ready on loopback."
    exit 0
  fi
  sleep 1
done
echo "$logs"
echo "::error::Playwright failed to start on loopback within 15 seconds."
exit 1
