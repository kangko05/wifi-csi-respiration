#!/bin/sh
# One-file Linux executable that carries its own Python, numpy and scipy: dist/breathd-<arch>.
# Built on Debian 11 so it runs on any Linux with glibc 2.31 or newer (Debian 11+, Ubuntu 20.04+, Raspberry Pi OS 11+).
# numpy and scipy are pinned to the versions Debian 12 ships, the ones the judge was verified with.
#   sh pack/build-exe.sh x86_64
#   sh pack/build-exe.sh aarch64     needs, once per boot of the build host: docker run --privileged --rm tonistiigi/binfmt --install arm64
set -e
cd "$(dirname "$0")/.."
arch=${1:?x86_64 or aarch64}
case "$arch" in x86_64) platform=linux/amd64 ;; aarch64) platform=linux/arm64 ;; *) echo "unknown arch $arch"; exit 1 ;; esac
out=${2:-dist}
mkdir -p "$out"
docker run --rm --platform "$platform" -v "$PWD":/src:ro -v "$PWD/$out":/dist python:3.11-slim-bullseye sh -ec '
    apt-get update -qq && apt-get install -y -qq binutils >/dev/null
    pip install -q --root-user-action=ignore numpy==1.24.2 scipy==1.10.1 pyinstaller
    mkdir /b && cd /b && cp -r /src/breathd . && printf "import sys\nfrom breathd.run import main\nsys.exit(main())\n" > entry.py
    pyinstaller -y --clean --onefile --name breathd-'"$arch"' entry.py >/build.log 2>&1 || { tail -30 /build.log; exit 1; }
    cp dist/breathd-'"$arch"' /dist/ && chown '"$(id -u):$(id -g)"' /dist/breathd-'"$arch"'
'
ls -la "$out/breathd-$arch"
