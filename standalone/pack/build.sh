#!/bin/sh
# Builds dist/breathd-<version>.tar.gz inside a Debian 12 container (Python 3.11, apt numpy and scipy):
#   breathd-<arch>   one-file executable for the container's architecture
#   breathd.pyz      compiled modules only, for any Debian 12 machine with python3-numpy and python3-scipy
# usage: sh pack/build.sh        (from standalone/)
set -e
cd "$(dirname "$0")/.."
version=$(date +%Y%m%d)
docker run --rm -v "$PWD":/src:ro -v "$PWD/dist":/dist debian:12 sh -ec '
    apt-get update -qq
    apt-get install -y -qq python3 python3-numpy python3-scipy python3-venv binutils >/dev/null
    python3 -m venv --system-site-packages /venv
    /venv/bin/pip install -q pyinstaller
    cp -r /src/breathd /work-src && mkdir -p /stage/breathd /out && cd /
    python3 -m compileall -q -b /work-src
    cp /work-src/*.pyc /stage/breathd/
    printf "import sys\nfrom breathd.run import main\nsys.exit(main())\n" > /stage/__main__.py
    python3 -m compileall -q -b /stage/__main__.py && rm /stage/__main__.py
    (cd /stage && python3 -m zipfile -c /out/breathd.pyz __main__.pyc breathd)
    mkdir /b && cd /b && cp -r /src/breathd . && printf "import sys\nfrom breathd.run import main\nsys.exit(main())\n" > entry.py
    /venv/bin/pyinstaller -y --clean --onefile --name breathd-$(uname -m) entry.py >/build.log 2>&1 || { tail -30 /build.log; exit 1; }
    cp dist/breathd-* /out/
    cp /src/pack/install.sh /src/pack/uninstall.sh /src/pack/breathd.service /src/pack/breathd.args /out/
    tar -C /out -czf /dist/breathd-'"$version"'.tar.gz .
    chown -R '"$(id -u):$(id -g)"' /dist
'
ls -la dist/
