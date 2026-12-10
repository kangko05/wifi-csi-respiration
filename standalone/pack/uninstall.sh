#!/bin/sh
# breathd 제거: sudo sh uninstall.sh  (/var/lib/breathd 의 녹화와 /etc/breathd.args 는 남긴다)
systemctl disable --now breathd 2>/dev/null
rm -f /etc/systemd/system/breathd.service
rm -rf /opt/breathd
systemctl daemon-reload
