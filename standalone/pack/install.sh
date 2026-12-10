#!/bin/sh
# breathd 설치. breathd-install.run 이 풀어서 부른다 (직접: sudo sh install.sh)
set -e
here=$(cd "$(dirname "$0")" && pwd)
arch=$(uname -m)
mkdir -p /opt/breathd
if [ -f "$here/breathd-$arch" ]; then
    install -m 755 "$here/breathd-$arch" /opt/breathd/breathd
    echo "실행파일 설치: breathd-$arch"
else
    echo "이 기계($arch)용 실행파일이 설치파일에 없습니다. x86_64, aarch64 만 들어 있습니다."
    exit 1
fi
[ -f /etc/breathd.args ] || install -m 644 "$here/breathd.args" /etc/breathd.args
install -m 755 "$here/uninstall.sh" /opt/breathd/uninstall.sh
install -m 644 "$here/breathd.service" /etc/systemd/system/breathd.service
systemctl daemon-reload
systemctl enable breathd
systemctl restart breathd
sleep 2
systemctl --no-pager --lines=5 status breathd || true
echo "설정: /etc/breathd.args (고친 뒤 sudo systemctl restart breathd)"
echo "제거: sudo sh /opt/breathd/uninstall.sh"
echo "화면: http://<이 기계>:8780/   기록: journalctl -u breathd -f"
echo "원시 패킷은 기본으로 저장하지 않습니다. 저장하려면 /etc/breathd.args 끝에 두 줄을 더합니다: --record 와 /var/lib/breathd"
