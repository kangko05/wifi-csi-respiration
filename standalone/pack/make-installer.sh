#!/bin/sh
# dist/breathd-install.run: one file that installs breathd as a service. It carries the executables for x86_64 and
# aarch64 (whichever exist in dist/) and picks the one for the machine, so the machine's Python does not matter.
#   sh pack/make-installer.sh      then on the target:  sudo sh breathd-install.run
set -e
cd "$(dirname "$0")/.."
stage=$(mktemp -d)
for arch in x86_64 aarch64; do [ -f "dist/breathd-$arch" ] && cp "dist/breathd-$arch" "$stage/"; done
cp pack/install.sh pack/uninstall.sh pack/breathd.service pack/breathd.args "$stage/"
cat > dist/breathd-install.run <<'HEAD'
#!/bin/sh
# breathd 설치: sudo sh breathd-install.run
set -e
[ "$(id -u)" = 0 ] || { echo "root 로 실행: sudo sh $0"; exit 1; }
dir=$(mktemp -d)
trap 'rm -rf "$dir"' EXIT
sed '1,/^__PAYLOAD__$/d' "$0" | tar -xz -C "$dir"
sh "$dir/install.sh"
exit 0
__PAYLOAD__
HEAD
tar -C "$stage" -cz . >> dist/breathd-install.run
chmod 755 dist/breathd-install.run
ls -la dist/breathd-install.run
