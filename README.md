# wifi-csi-respiration (demo-ui)

## 준비

```
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt      # Windows
.venv/bin/pip install -r requirements.txt          # Linux
```

Python 3.10 이상. 아래 명령은 저장소 루트에서 실행한다. Windows에서는 `python -X utf8`로 실행한다.

보드 셋이 필요하다. 케이스 TX/RX 펌웨어는 이 저장소에 없다(별도 저장소, ch157, ESP-NOW 100 Hz, RX가 CSI를 ARI2 패킷으로 ESP-NOW 중계).
메인 ESP는 이 저장소 `firmware/csi-main`을 올린다. 케이스와 같은 채널(`MAIN_WIFI_CHANNEL` 157)과 케이스 MAC 접두(`LINK_TX_SOURCE_MAC_PREFIX` 끝 0x64)여야
스트림이 들어온다. 들어오는지 확인: `python tools/ari2_watch.py <포트> 15` 에 `room=2 node=1`과 `room=2 node=2`가 약 100/s로 찍혀야 한다.
`--serial`에 넣는 값은 메인 ESP의 USB 시리얼 번호다(Windows 장치 관리자, Linux `ls /dev/serial/by-id/`).

## 실행

```
python tools/demo_ui.py demo --serial <메인 ESP USB serial> --room 2 --node 2 --start-delay 60 --port 8080
```

같은 네트워크의 폰이나 노트북에서 `http://<이 PC IP>:8080/`을 연다.

1. **calibrate** 를 누르고 방을 비운다. 60초 뒤 3분 동안 빈방 기준선을 잰다. 인형은 꺼 둔다. 창문과 선풍기는 닫고 끈다.
   결과는 `baselines/2_2.json`에 저장되고 페이지에 "기준선 완료"가 뜬다.
   **"기준선 완료, 경고: baseline self-check …"** 가 뜨면 빈방 녹화가 자기 기준선에서 호흡으로 판정된 것이다. 방의 주기 성분(바람, 선풍기, 기계)이
   호흡 대역에 있다는 뜻이니 원인을 치우고 다시 잰다. 그대로 두면 빈방에서 "호흡 있음"이 뜰 수 있다. 기준선 파일은 경고가 있어도 저장된다.
   `baseline refused: room line at …` 는 다른 경우다. 호흡 대역 안에 또렷한 선이 있어 파일을 쓰지 않았으니 반드시 다시 잰다.
2. **start** 를 누르고 인형을 켠다. 인형 가슴은 케이스와 메인 ESP가 있는 쪽을 보게 두고, 켠 뒤에는 만지지 않는다.
   세부 줄의 `점수 / 문턱 (×배수)`가 3배를 넘으면 아래 결과 표의 조건이다. 2배 아래에 머물면 그 자리에서는 멈춤 판정이 늦거나 빠진다.
3. 페이지 상태: 준비 중 → 확인 중 n/2 → **호흡 있음**(호흡수 표시) → **무호흡**(멈춤 뒤 약 25초) → 호흡 있음(재개 뒤 수 초~50초).
   "움직임"은 그 창에 큰 움직임이 있어 판정을 멈춘 것이고 상태는 유지된다. "CSI 멈춤"·"입력 끊김"은 보드 쪽 문제다.
4. **stop** 으로 끝낸다. 녹화(`recordings/<세션>/`), 판정 틱, 마커, 로그가 한 폴더에 남는다.

- 보드나 인형 자리를 옮기면 기준선을 다시 잰다. 기준선은 그 자리의 빈방 값이다.
- 보드 없이 페이지만 보려면 `--fake`.

## 녹화 다시 판정

```
python -m breathing replay   recordings/<세션> --source ari2 --room 2 --node 2 --baseline-file baselines/2_2.json
python -m breathing check    recordings/<세션>                                   # 마커 기준 PASS/FAIL (멈춤 → 40 s 안 APNEA)
python -m breathing baseline recordings/<세션> --source ari2 --room 2 --node 2 --baseline HH:MM:SS-HH:MM:SS --out baselines/x.json
python tools/segment_report.py recordings/<세션> --room 2 --node 2 --baseline-file baselines/2_2.json   # 구간별 점수·봉우리
python tools/variant_replay.py 1103 --current-baseline-only   # 11-02·11-03 세션의 정확도 표 (진입 지연, 놓침, 거짓, 복귀)
```

csi-link 녹화(`frames.bin.gz`)는 `--source frames`. 밴드 기본값은 인형용 10–20/분이고 `--band 8 24`처럼 바꿀 수 있다.
`check`는 녹화 중 마커 페이지(`:8090`, 세션과 함께 뜬다)에서 인형 켬·멈춤·재개를 눌러 둔 세션에서만 쓸 수 있다. 시연에는 필요 없다.

## 테스트

```
pip install pytest
python -m pytest -q        # 101 passed (2026-11-03)
```

## 판정 규칙

- **호흡 있음.** 60초 창(10초 이동)마다 호흡 대역(10–20/분) 봉우리 / 탐색대역 중앙값 점수를 빈방 기준선 문턱(중앙값 + 3·MAD, 최소 1.5배)과 비교한다.
  문턱을 넘고 봉우리가 대역 안인 창이 2개 연속이면 호흡 있음.
- **무호흡.** 호흡 중에는 5초마다 최근 30초 창을 같은 점수로 본다. 연속 2단계가 바닥 2.0 아래면 무호흡(멈춤 뒤 약 25초, 최대 40초).
  큰 움직임이 있는 단계는 세지 않는다. 다시 2단계가 3.0 이상이면 호흡 있음으로 돌아온다. 약 40초보다 짧은 멈춤은 구조상 보지 않는다.
- **종료.** 선도 움직임도 5분 없으면 신호 없음으로 돌아간다.
- 기준선을 만들 때 큰 움직임 창과 선이 선 창은 뺀다(절반 이상은 남긴다). 대역 밖 방 선은 notch로 비우고, 대역 안 선은 거부한다.
- 숫자는 전부 `breathing/scoring.py`의 `JudgeConfig`에 있고, 각 값 옆에 그 값을 정한 측정이 적혀 있다.

## 결과

회의실 인형(15–20/분) 녹화를 지금 기본값으로 재생한 값이다(2026-11-02·11-03).

- 신호가 센 자리: 멈춤 25/25 검출, 무호흡 표시까지 23–25초, 재개 뒤 복귀 3–18초, 호흡 중 "호흡 있음" 93–95 %.
- 호흡 중 거짓 무호흡이 시간당 약 3회 나온다(15–25초 지속).
- 신호가 약한 자리: 멈춤은 잡히지만 "호흡 있음"이 34–71 %로 떨어지고 복귀가 40초 넘게 늘어난다.
- 40초보다 짧은 멈춤은 보지 않는다(30초 창 두 단계 규칙).

세션별 표와 변형 비교는 `docs/20261103-variant-replay-results.md`에 있다.

## 한계

- 위 숫자는 신호가 센 자리의 값이다. 같은 자리에서도 몇 분 사이에 신호가 3배 약해진 적이 있고, RSSI·AGC로는 안 보인다. 원인은 못 갈랐다.
- 호흡과 방의 다른 주기 운동(바람, 선풍기)을 가르지 못한다.
- 빈방에서 "호흡 있음"이 뜰 수 있다. 보정 자기 점검 경고가 알려 주지만 막지는 못한다.
- 숫자는 모두 인형이다.
