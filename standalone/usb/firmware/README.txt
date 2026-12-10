ESP32-C5 펌웨어 이미지 (집 측정 구성, 2026-11-17 빌드)

  main-2000000/   메인 보드. USB로 PC에 꽂는 보드. 시리얼 2000000 baud.
  tx-room100/     송신 보드
  rx-room100/     수신 보드
  src/            소스. main-src (메인), case-src (송신·수신), main-change.diff (방 번호 매핑 변경분)

굽기 (esptool, 보드마다 한 번):

  esptool --chip esp32c5 -p <포트> -b 921600 write_flash \
      0x2000 bootloader.bin  0x8000 partition-table.bin  0x10000 <csi-main.bin | tx.bin | rx.bin>

메인이 내는 링크 이름: r1n2 (송신→메인), r2n2 (수신→메인).

판정기 켜기 (메인을 USB로 꽂은 PC에서):

  breathd-usb.exe COM5                       윈도우. 포트 이름은 장치 관리자에서 본다.
  sudo ./breathd-usb-x86_64 /dev/ttyUSB0     리눅스
