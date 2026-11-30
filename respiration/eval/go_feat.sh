#!/bin/sh
# 저장된 r1n2 스트림 전부에서 특징을 뽑고, 이어서 고치기 전 판정기를 돌린다.
cd "$(dirname "$0")"
S=$(ls /mnt/tank/wifi-csi/cache/resp-try02/raw/ | grep r1n2 | tr '\n' ' ')
L=$HOME/.cache/respiration-check/try02
../.venv/bin/python run_feat.py $S > $L/run_feat.log 2>&1
[ "$1" = "old" ] && ../.venv/bin/python run_old.py $S > $L/run_old.log 2>&1
