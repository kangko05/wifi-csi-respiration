# 2026-12-10 기록: 독립 실행파일(breathd)과 회사 쪽 연결

12-09 밤부터 12-10 오전까지 한 일이다. 판정 계산(v3 CIR 분류기, 점수 0.6 이상, 호흡수 24/분 이하, 무호흡은 갱신 2번 연속)은 바꾸지 않았다. 내 저장소에는 `standalone/`을 커밋해 올렸다(맨 끝 "12-10 오전에 더한 것"). 회사 쪽 저장소는 커밋하지 않았다.

## 정해진 것

- 12-10 설치는 **호흡을 따로 도는 실행파일로** 낸다. 회사 쪽 코드와 합치는 일은 이번에 하지 않는다(시간이 없고, 손대다 깨지면 안 됨).
- 코드는 넘기지 않는다. 실행파일 또는 설치파일로 낸다. 파이썬 버전에 묶이지 않아야 한다.
- 모델은 따로 보이는 파일로 두지 않는다. 파이썬 딕셔너리로 코드에 넣었다(`standalone/breathd/model.py`). npz와 값이 비트 단위로 같다.
- 움직임이 있으면 MOTION 상태를 따로 두지 않고 **호흡수 없는 "호흡"**으로 낸다(reason은 "motion"). 무호흡 세던 횟수는 0으로 돌린다.
- 입력은 포트를 엿듣는 방식(`--sniff 인터페이스:포트`)을 넣었다. 회사 프로그램이 포트를 잡고 있어도 옆에서 읽으므로 저쪽에 물어볼 것이 없다. 리눅스 전용이다.
- 방 번호·노드 번호로 거르기 전에 전부 받는다. 방마다 판정기를 하나씩 둔다.
- 측정 데이터는 저장하지 않는 것이 기본이다. `--record DIR` 옵션은 남아 있다.

## 안 정해진 것 (현장에서 정할 것)

- (12-10 오전에 정함) 내 실행파일을 따로 돌리고 입력은 엿듣기로 받는다. 메인모듈이 리눅스인지는 현장에서 확인한다.
- 윈도우 노트북이면: 그 PC가 패킷 목적지이고 저쪽 프로그램이 3333을 잡고 있지 않을 때만 `breathd.exe --port 3333`이 된다. 아니면 사본을 다른 포트로 보내 달라고 해야 한다.
- 회사 쪽 낙상 서버의 "가만히 있음" 상태(`static`, `sit_still`, `lie_still`)를 호흡에 잇는 일. 저쪽 코드를 더 봐야 해서 미뤘다.

## 회사 쪽 구조 (읽어서 확인한 것)

저장소는 `/home/kang/.workspace/arimo-fall-ui`다. 서비스는 `hub/systemd/`에 있다.

| 서비스 | 파일 | 포트 | 하는 일 |
| --- | --- | --- | --- |
| `arimo-solo-forward` | `solo_forward.py` | UDP 3333 (192.168.4.1) | 받은 패킷을 3336과 3335로 복사 |
| `arimo-solo-receiver` | `central_monitor.py` | UDP 3336, HTTP 8080 | 녹화, 재실, 호흡 |
| `arimo-solo-fall` | `realtime_fall_server.py` | UDP 3335, HTTP 8091 | 낙상. 8080의 `/api/state`를 읽음 |
| | `fw_server.py` | TCP 3334 | 펌웨어. 우리 UDP 3334와 겹치지 않음 |

- 패킷은 ARI2다. 40바이트 헤더 뒤에 int8 IQ가 온다. 4번 바이트가 방, 5번 바이트가 노드다. 링크 이름은 `r<방>n<노드>`다.
- 수신기는 호흡에 프로세스 안에서 넘긴다. `respiration.push(frame, now, payload)`로 쌓고 5초마다 `breath.feed(batch)`를 부른다. batch는 `[(수신 시각 ns, 패킷 바이트)]`이고 방 하나, 고른 노드 하나(`nodes.json`, 기본 노드 1)다.
- 재실은 120초 창을 20초마다 본다. 움직임은 `default_trigger`(2.5초 동안 `motion_snr` −8 dB 이상)다.
- 저쪽 모델 파일은 저장소에 없다(`.gitignore`가 `*.onnx *.npz *.pt`를 막고, 릴리스 tar.gz로 따로 냄).

## 만든 것

### 독립 실행파일 (`standalone/`, 내 저장소, 추적 안 됨)

- `breathd/`: `judge.py`(판정), `classify.py`, `model.py`(모델 값), `candidates.py`, `motion.py`, `presence.py`, `source.py`(UDP·엿듣기·녹화 재생), `run.py`(실행), `page.py`(화면).
- `pack/`: `build-exe.sh <x86_64|aarch64>`(Debian 11 기반, PyInstaller 한 파일), `make-installer.sh`, `install.sh`, `uninstall.sh`, `breathd.service`, `breathd.args`, `build-windows.sh`, `build-core.sh`. `build.sh`와 `build-arm.sh`는 Debian 12 기반이라 쓰지 않는다. `model_cir_w60.npz`는 원본 보관용이고 묶이지 않는다.
- 기본값: `--port 3334`, `--http 8780`, 화면은 `0.0.0.0`에 열림.

### 가져갈 파일 (`standalone/dist/`)

| 파일 | 쓰는 곳 | 실행 |
| --- | --- | --- |
| `breathd-install.run` (94 MB) | 리눅스. x86_64와 ARM64 둘 다 들어 있음 | `sudo sh breathd-install.run` |
| `breathd-x86_64`, `breathd-aarch64` | 설치 없이 바로 켤 때 | `sudo ./breathd-x86_64 --sniff 인터페이스:3333` |
| `breathd.exe` (59 MB) | 윈도우 | `breathd.exe --port 3333` |
| `breathd-core-py311/312/313.zip` | 낙상 모듈이 직접 부를 때(pyc만 들어 있음) | zip 안 `README.txt` |

`breathd-20261209.tar.gz`와 `compat/`는 중간 산출물이다.

### 메인모듈에서 켜는 순서

1. `sudo sh breathd-install.run`
2. `ip a`로 모듈이 붙는 인터페이스 이름을 본다.
3. `/etc/breathd.args`에 두 줄을 더한다: `--sniff`, `인터페이스:3333`
4. `sudo systemctl restart breathd`
5. `journalctl -u breathd -f`. 1분 뒤부터 5초마다 방별 판정이 나온다. 화면은 `http://그기계:8780/`.

### 회사 저장소 로컬 브랜치 `hub/breath-v3` (커밋·푸시 안 함)

- `hub/breathd/`에 판정 파일을 복사하고 `hub_room.py`로 저쪽 호흡 자리에 이었다. 여기 `classify.py`는 아직 npz를 읽는다(모델 임베딩과 방별 판정은 반영하지 않음).
- `respiration_runtime.py`: `ARIMO_BREATH_ENGINE`(기본 `v3`, `v1`이면 옛 판정기). 재실 absent면 ABSENT, 저쪽 움직임 트리거가 켜지면 호흡수 없는 호흡.
- `central_monitor.py`: 방마다 0.5초에 한 번 움직임을 넘김. 표시 문구에 ABSENT 추가.
- `.gitignore`에 `!hub/breathd/model_cir_w60.npz` 예외를 넣었다.
- **이 브랜치는 판정 소스가 들어 있어 원격에 올리면 안 된다.**

## 확인한 것

- 긴 녹화(방, 링크 둘, `--only r1n2,r2n2`): 최종 소스와 최종 x86_64 실행파일 모두 처음 확인본과 951줄이 같고 다른 줄은 0이다.
- x86_64 실행파일, 짧은 녹화 57줄: Debian 11·12, Ubuntu 20.04·22.04·24.04에서 기준과 다른 줄 0.
- ARM64 실행파일(에뮬레이션): Debian 11·12, Ubuntu 20.04·22.04에서 켜짐. Debian 11에서 57줄 중 다른 줄 0.
- 엿듣기: 포트 주인 옆에서 방 100과 101(노드 1·2)을 따로 판정했다(호흡 17.7/분, 7.2/분). 도는 동안 임시 폴더에 모델 파일 0개. 90초 끊겨도 죽지 않고 방별 판정불가를 낸다.
- 설치파일: amd64 둘(Debian 11, Ubuntu 24.04)과 arm64 둘(Ubuntu 22.04, Debian 12, 에뮬레이션)에서 맞는 실행파일을 깔고, 켜지고, 제거까지 됐다. `systemctl`은 가짜로 대신했다.
- core zip: py311과 py313에서 판정 57개가 같고 잘못된 입력 19가지를 견딘다. py312는 만들기만 했다.
- `breathd.exe`: Wine에서 마지막 판정 숫자가 같다. 한글은 Wine 콘솔에서 `??`로 나온다.
- 회사 브랜치: 저쪽 단위 테스트 228개 통과(main과 같음). `_job`을 노드 하나와 노드 둘로 끝까지 돌림. 스레드·프로세스 방식 각각 100초 실시간. 저쪽 움직임 트리거는 방 녹화 2시간 36분에서 5번(갱신 4개), 거실 0번.

## 이날 고친 결함

잘못된 입력 시험과 검토에서 나온 것이다.

- 70초 넘게 끊긴 뒤 링크가 모두 빠지면 빈 목록의 `min()`으로 죽었다. 실사용에서 나는 것이다.
- 호스트 시계가 앞으로 뛰면 판정이 1만 7천 개 쏟아졌다. 뒤로 뛰면 멈췄다. 앞은 다음 갱신 시각을 당겨 오고, 뒤는 방을 새로 시작한다.
- 한 번 정해진 부반송파 수가 링크에 영영 묶였다. 링크가 빠졌다 돌아오면 다시 정한다.
- 엿듣기 권한 없음·포트 사용 중일 때 트레이스백 대신 한 줄 안내를 낸다.
- Debian 12에서 만든 실행파일은 Ubuntu 22.04와 Debian 11에서 안 떴다(GLIBC 2.35/2.36 요구). Debian 11에서 다시 만들었다.
- 회사 브랜치: 판정이 예외를 내도 재실은 계속 돈다. 안 쓰는 노드의 패킷이 쌓이지 않게 상한을 뒀다.

## 확인하지 못한 것

- **실제 ARM 기계에서의 속도.** 에뮬레이션에서는 갱신 하나에 6~13초가 나왔는데 에뮬레이션 숫자라 의미가 없다. 이 서버(x86)에서는 방 하나(링크 둘)에 약 0.4초다. 현장에서 출력 끝의 `ms`가 5초 아래인지 본다. 방이 많으면 더 든다.
- **실제 systemd에서 서비스로 뜨는 것**과 엿듣기 권한(`CAP_NET_RAW`). 안 뜨면 `sudo`로 실행파일을 직접 켠다.
- **실제 윈도우.**
- 현장 기계의 OS와 `uname -m`.

## 알고도 그대로 둔 것

- 화면이 `0.0.0.0`에 열리고 인증 없이 멈춤 버튼이 있다.
- 독립 실행에서 CSI가 얼어붙는 고장이 호흡으로 판정될 수 있다. 확인하지 않았다.
- `--record`를 쓸 때 `index.tsv`는 `--keep-gb` 계산에 안 들어간다.
- 부반송파 수가 흐름 도중에 바뀌면 그 링크가 70초 빠진 뒤에야 돌아온다.
- 케이스 링크 하나만 쓰면 무호흡 오표시가 많다는 앞선 결과(방 403개 중 73, 거실 274개 중 64)는 그대로다.

## 그 밖

- ARM64 에뮬레이션을 ksrv에 등록했다(`tonistiigi/binfmt`). 재부팅하면 사라진다.
- 집 측정(데스크톱 중계, ksrv 녹화 `/tank/wifi-csi/recordings/20261209_220623_home_live_v2human`, `live_v3.py` 둘, `relay_ui.py`)은 밤새 켜 두었다. 끄지 말라는 지시가 있었다.

## 12-10 오전에 더한 것

### 정해진 것

- 현장에서는 **내 실행파일을 따로 돌리고 3333 포트를 엿듣는다.** 순서는 위 "메인모듈에서 켜는 순서"와 같다. 인터페이스는 192.168.4.1이 붙은 것이다.
- USB로 내 보드를 돌리라고 할 때를 대비해 USB용을 **기존 것과 따로** 준비했다. `breathd/`와 `dist/`는 손대지 않았다.
- 펌웨어는 보여 줘도 된다. 다만 AP 이름·비밀번호는 쓰지 않으니 뺀다.

### USB용 (`standalone/usb/`)

- `breathd_usb.py`: USB 포트를 읽어 ARI2 패킷을 같은 PC의 UDP 3399로 넘기고, 바뀌지 않은 `breathd`를 그 포트로 띄운다. 실행파일 하나다. `--only`를 안 주면 `r1n2,r2n2`(방 100 쌍)로 잡는다(내가 정함. 집 메인은 송신·수신을 방 번호 1, 2로 따로 붙여서 그대로 두면 링크 하나짜리 방 둘이 된다). 기본 2000000 baud, `--baud`로 바꾼다.
- `build.sh <x86_64|aarch64|windows>` → `usb/dist/breathd-usb-x86_64`, `breathd-usb-aarch64`, `breathd-usb.exe`.
- 실행: `breathd-usb.exe COM5`, `sudo ./breathd-usb-x86_64 /dev/ttyUSB0`. 화면은 같은 8780.
- `firmware/`: 이미지 셋(`main-2000000`, `tx-room100`, `rx-room100`), 소스(`src/`), 굽는 방법 `README.txt`. 원본은 `/tank/wifi-csi/projects/thinkpad/wifi-csi-tests/csi-pipeline/firmware-home/20261117/`와 `/tank/wifi-csi/projects/desktop-q20io5g/windows/csi-flash/`다. 복사본에서 `ap_secret.h`, 빌드 로그 여섯 개, `.cache`, 방 101 쌍, `main-921600`을 뺐다. 이미지 세 벌 안에 AP 이름·비밀번호 문자열은 없다(검색으로 확인).

### USB용에서 확인한 것

- 리눅스 x86_64 실행파일에 가짜 USB 포트(pty)로 짧은 녹화(`20261209_215808_home_live_v2human`, 약 5분)를 실시간으로 흘렸다. 여섯 링크가 초당 약 100개로 들어왔고 판정은 준비 11, 호흡 45, 무호흡 1로 기준 실행과 개수가 같다. 5초 눈금이 실제 시계를 따라 줄마다의 호흡수는 기준과 다르다.
- 포트가 사라지면 2초마다 다시 열고 그동안 판정불가를 낸다. 잘못된 포트 이름은 한 줄 안내 뒤 끝난다.
- 확인 못 한 것: 실제 보드(진짜 포트를 2000000 baud로 여는 것), 윈도우용과 ARM용 실행(빌드만 됨).

### 커밋

- `c7c1f40`: `standalone/` 소스 105개 파일(판정 코드, 모델 값, 빌드·설치 스크립트, USB용, 펌웨어 이미지와 소스). 펌웨어 소스의 `managed_components`와 `sdkconfig.old`는 뺐다.
- `f4b569d`: 실행파일과 설치파일 10개(`standalone/dist/`의 일곱, `standalone/usb/dist/`의 셋). `dist/`는 무시 목록에 있어 이름을 지정해 넣었다. 설치파일이 90 MB라 GitHub 100 MB 제한에 가깝다.
- 둘 다 `origin/v3`에 올라갔다. **이 저장소는 로그인 없이 읽힌다(공개).** 12-10 오전에 인증 없이 `git ls-remote`로 확인했다. 판정 소스와 모델 값이 공개 상태다.
