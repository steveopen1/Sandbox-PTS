#!/usr/bin/env bash
# Runs Chromium inside a container (no sandbox, small /dev/shm, no GPU).
exec /usr/bin/chromium --no-sandbox --disable-dev-shm-usage --disable-gpu \
     --window-size=1280,800 --password-store=basic "$@"
