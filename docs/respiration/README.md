# WiFi CSI 호흡 판정기

사용자가 수집한 ARI2 CSI를 읽고, 60초 창을 5초마다 갱신해 호흡 상태를 출력한다. 기본 모델은 코드와 함께 제공한다. 빈방 보정이나 별도 모델 학습은 필요하지 않다.

## 설치

저장소 루트에서 Python 3.11 이상으로 실행한다.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

## 자신의 녹화로 실행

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
