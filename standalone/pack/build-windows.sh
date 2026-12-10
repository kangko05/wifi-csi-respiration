#!/bin/sh
# Builds dist/breathd.exe (Windows x64, one file) under Wine: Python 3.11 embeddable, numpy, scipy, PyInstaller.
# usage: sh pack/build-windows.sh        (from standalone/)
set -e
cd "$(dirname "$0")/.."
mkdir -p dist
docker run --rm -v "$PWD":/src:ro -v "$PWD/dist":/dist electronuserland/builder:wine sh -ec '
    export WINEDEBUG=-all WINEPREFIX=/tmp/wp
    cd /tmp
    curl -sSLO https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip
    curl -sSLO https://bootstrap.pypa.io/get-pip.py
    mkdir py && cd py && unzip -q ../python-3.11.9-embed-amd64.zip && sed -i "s/#import site/import site/" python311._pth
    wine python.exe ../get-pip.py -q >/dev/null 2>&1
    wine python.exe -m pip install -q numpy==1.26.4 scipy==1.13.1 pyinstaller >/dev/null 2>&1
    mkdir /b && cd /b && cp -r /src/breathd . && rm -rf breathd/__pycache__
    printf "import sys\nfrom breathd.run import main\nsys.exit(main())\n" > entry.py
    wine /tmp/py/python.exe -m PyInstaller -y --clean --onefile --name breathd --distpath /b/out --workpath /tmp/bw entry.py >/build.log 2>&1 || { tail -30 /build.log; exit 1; }
    cp /b/out/breathd.exe /dist/
    chown '"$(id -u):$(id -g)"' /dist/breathd.exe
'
ls -la dist/breathd.exe
