# 회의실 인형 호흡 판정기

복사 기준은 respiration 실험 저장소의 커밋 `2b1e9ba`이다. 현재 저장소 루트에서 다음과 같이 실행한다. 판정에는 Python 3.11 이상과 NumPy, SciPy가 필요하다.

```sh
cd respiration
python live2.py /path/to/ari2-recording --meeting-model model.meeting.json --out /tmp/meeting.tsv
python -m unittest discover -s tests
```

판정기는 ARI2 녹화에서 링크별 60초 창을 5초마다 갱신한다. 시리얼 녹화 파일과 압축 녹화 파일을 읽고, 두 링크의 주기 후보를 진폭·위상·CIR 특징으로 판정한다. 녹화가 진행 중일 때는 `--follow`를 추가한다. 회의실 모델을 쓰려면 `--meeting-model`을 지정한다.

[회의실 결과와 채점 조건](HOURLY_CHECK.md) · [날짜별 모델 평가](MEETING_CHECK.md) · [측정 자료 위치](DATA.md)

실행용 모델과 평가 스크립트를 포함한다. 날짜별 성능을 재현하려면 측정 원본 또는 후보 캐시, 참값 표가 필요하다. 과거 실험 스크립트 일부는 당시 작업 환경의 경로를 사용한다.
