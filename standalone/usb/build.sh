#!/bin/sh
# breathd-usb: breathd plus the USB reader in one file, built the same way as pack/build-exe.sh and
# pack/build-windows.sh. breathd/ is used as it is. Output: usb/dist/.
#   sh usb/build.sh x86_64
#   sh usb/build.sh aarch64      needs, once per boot of the build host: docker run --privileged --rm tonistiigi/binfmt --install arm64
#   sh usb/build.sh windows
set -e
cd "$(dirname "$0")/.."
mkdir -p usb/dist
own="$(id -u):$(id -g)"
case "${1:?x86_64, aarch64 or windows}" in
windows)
    docker run --rm -v "$PWD":/src:ro -v "$PWD/usb/dist":/dist electronuserland/builder:wine sh -ec '
        export WINEDEBUG=-all WINEPREFIX=/tmp/wp
        cd /tmp
        curl -sSLO https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip
        curl -sSLO https://bootstrap.pypa.io/get-pip.py
        mkdir py && cd py && unzip -q ../python-3.11.9-embed-amd64.zip && sed -i "s/#import site/import site/" python311._pth
        wine python.exe ../get-pip.py -q >/dev/null 2>&1
        wine python.exe -m pip install -q numpy==1.26.4 scipy==1.13.1 pyserial==3.5 pyinstaller >/dev/null 2>&1
        mkdir /b && cd /b && cp -r /src/breathd . && rm -rf breathd/__pycache__ && cp /src/usb/breathd_usb.py entry.py
        wine /tmp/py/python.exe -m PyInstaller -y --clean --onefile --name breathd-usb --distpath /b/out --workpath /tmp/bw entry.py >/build.log 2>&1 || { tail -30 /build.log; exit 1; }
        cp /b/out/breathd-usb.exe /dist/ && chown '"$own"' /dist/breathd-usb.exe
    '
    ls -la usb/dist/breathd-usb.exe ;;
x86_64|aarch64)
    arch=$1
    [ "$arch" = x86_64 ] && platform=linux/amd64 || platform=linux/arm64
    docker run --rm --platform "$platform" -v "$PWD":/src:ro -v "$PWD/usb/dist":/dist python:3.11-slim-bullseye sh -ec '
        apt-get update -qq && apt-get install -y -qq binutils >/dev/null
        pip install -q --root-user-action=ignore numpy==1.24.2 scipy==1.10.1 pyserial==3.5 pyinstaller
        mkdir /b && cd /b && cp -r /src/breathd . && rm -rf breathd/__pycache__ && cp /src/usb/breathd_usb.py entry.py
        pyinstaller -y --clean --onefile --name breathd-usb-'"$arch"' entry.py >/build.log 2>&1 || { tail -30 /build.log; exit 1; }
        cp dist/breathd-usb-'"$arch"' /dist/ && chown '"$own"' /dist/breathd-usb-'"$arch"'
    '
    ls -la "usb/dist/breathd-usb-$arch" ;;
*) echo "unknown target $1"; exit 1 ;;
esac
