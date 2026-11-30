# WiFi CSI 호흡 판정기

ARI2 보드의 UDP 또는 USB 시리얼 패킷을 메모리에서 바로 판정한다. 기본 모델은 함께 제공한다. 판정은 최근 60초를 사용하며 5초마다 갱신한다.

## 설치

저장소 루트에서 Python 3.11 이상으로 실행한다.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

## 장비에서 바로 실행

UDP 출력이 설정된 csi-main 보드의 네트워크에 컴퓨터를 연결한다. 보드의 송신 목적지는 이 컴퓨터가 패킷을 받을 수 있는 주소와 포트여야 한다. 다음 명령은 기본 UDP 포트 3334에서 수신하고 터미널에 상태를 표시한다.

```sh
python respiration/live2.py
```

USB로 연결한 ARI2 보드는 해당 시리얼 포트를 직접 지정한다. Linux에서는 실제 장치 경로를, Windows에서는 COM 포트 이름을 사용한다. 기본 속도는 921600 baud다.

```sh
python respiration/live2.py --serial /dev/ttyUSB0
```

기본 링크는 `r1n2`, `r2n2`다. 한 링크만 사용하면 `--streams r1n2`를 추가한다. 원시 패킷은 디스크에 쓰지 않는다. 판정 결과를 저장할 때만 `--out result.tsv`를 지정한다. 종료는 Ctrl+C다.

## 기존 녹화 재생 (선택)

아래의 `./my-recording`을 본인의 녹화 폴더로 바꾼다. ARI2 gzip 형식은 `chunk_*.ari.gz` 파일을, csirec 시리얼 녹화는 같은 폴더의 `index.tsv`와 `stream_*.bin` 파일을 읽는다. 입력은 해당 형식을 쓰는 CSI 녹화기에서 준비한다.

```sh
python respiration/live2.py ./my-recording --out result.tsv
```

기본 스트림은 `r1n2`와 `r2n2`다. 다른 구성이라면 실제 패킷의 room과 node 번호에 맞춰 지정한다. 예를 들어 room 1, node 2 한 링크만 쓰려면 다음과 같이 실행한다.

```sh
python respiration/live2.py ./my-recording --streams r1n2 --out result.tsv
```

녹화기가 쓰고 있는 폴더를 계속 따라가려면 `--follow`를 추가한다. 종료하려면 Ctrl+C를 누른다.

## 출력과 확인

터미널에 판정이 표시된다. `--out`을 주면 TSV의 `state`에 호흡·무호흡·움직임·판정불가·모름이 기록된다. `why`는 판정 사유, `link`는 선택한 링크, `rate_per_min`은 호흡 판정 시 추정한 분당 호흡수다. 첫 창이 채워지는 동안에는 확정 판정이 제한된다.

기본 모델은 회의실 인형에서 평가한 실험용 모델이다. 사람의 무호흡을 진단하는 용도로 검증되지 않았다. 입력 처리와 판정 테스트는 자체 생성한 값으로 실행할 수 있다.

```sh
(cd respiration && python -m unittest discover -s tests)
```
