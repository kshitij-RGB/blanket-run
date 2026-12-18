#!/usr/bin/env bash
# Headless Chromium needs libnspr4/libnss3/libasound2. Without sudo: download the .debs and unpack them
# into e2e/.libs (gitignored); run-e2e.sh puts that on LD_LIBRARY_PATH.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$here/.libs/debs" && cd "$here/.libs/debs"
apt-get download libnspr4 libnss3 libasound2t64 >/dev/null
for d in *.deb; do dpkg -x "$d" "$here/.libs/root"; done
echo "unpacked into $here/.libs/root"
