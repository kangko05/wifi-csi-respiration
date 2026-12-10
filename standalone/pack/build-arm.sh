#!/bin/sh
# Builds dist/breathd-aarch64, the one-file executable for ARM64 Linux, in an emulated Debian 12 arm64 container
# (same recipe as build.sh). Needs ARM emulation registered once on the build host:
#   docker run --privileged --rm tonistiigi/binfmt --install arm64
# usage: sh pack/build-arm.sh        (from standalone/)
set -e
cd "$(dirname "$0")/.."
mkdir -p dist
docker run --rm --platform linux/arm64 -v "$PWD":/src:ro -v "$PWD/dist":/dist debian:12 sh -ec '
    apt-get update -qq
    apt-get install -y -qq python3 python3-numpy python3-scipy python3-venv binutils >/dev/null
    python3 -m venv --system-site-packages /venv
    /venv/bin/pip install -q pyinstaller
    mkdir /b && cd /b && cp -r /src/breathd . && printf "import sys\nfrom breathd.run import main\nsys.exit(main())\n" > entry.py
    /venv/bin/pyinstaller -y --clean --onefile --name breathd-$(uname -m) entry.py >/build.log 2>&1 || { tail -30 /build.log; exit 1; }
    cp dist/breathd-aarch64 /dist/ && chown '"$(id -u):$(id -g)"' /dist/breathd-aarch64
'
ls -la dist/breathd-aarch64
