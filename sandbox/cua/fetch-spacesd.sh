#!/usr/bin/env bash
# Fetch the glibc (desktop-capable) release build of cua-spacesd into this directory.
#
# The static cua-spacesd shipped inside the `cua` Python wheel and the `cua-cli` tarball is the
# headless musl build: its Computer/Windows/Accessibility/Stream services are stubbed and it
# links no cua-driver tools (build-info: codecs_compiled=[], tools_count=0). The desktop
# provider lives in the glibc release build (codecs: openh264/..., tools_count=63), which is
# what the official ghcr.io/trycua/linux images ship. Download it here, then build the image.
set -euo pipefail

VERSION="${CUA_SPACESD_VERSION:-0.19.1}"
URL="${CUA_SPACESD_URL:-https://github.com/trycua/cua/releases/download/cua-spacesd-v${VERSION}/cua-spacesd-linux-x86_64.tar.gz}"
SHA256="${CUA_SPACESD_SHA256:-7845ae3df7a32940d3860d929e7d258f00e6a8c1d4bb72b7b467c4877097e096}"
# CN networks: prefix with https://gh-proxy.com/ to reach GitHub release assets.
#   CUA_SPACESD_URL="https://gh-proxy.com/${URL}" ./fetch-spacesd.sh
HERE="$(cd "$(dirname "$0")" && pwd)"

curl -fsSL --retry 5 --retry-delay 3 -o "$HERE/cua-spacesd.tar.gz" "$URL"
echo "$SHA256  $HERE/cua-spacesd.tar.gz" | sha256sum -c -
tar xzf "$HERE/cua-spacesd.tar.gz" -C "$HERE" cua-spacesd
rm -f "$HERE/cua-spacesd.tar.gz"
chmod +x "$HERE/cua-spacesd"
"$HERE/cua-spacesd" build-info | head -20
