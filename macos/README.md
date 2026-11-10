# Mac 앱

Owned First와 같은 AppKit + WebKit 독립 창으로 기존 영수증 대시보드를 엽니다.
브라우저나 터미널을 먼저 열 필요가 없습니다. 같은 작업 폴더의 실행 중인 서버를
재사용하며 서버가 없으면 자동으로 시작합니다. 다른 서비스나 다른 작업 폴더가
주소를 사용 중이면 연결을 거부합니다.

```bash
python3 macos/build.py --install
```

- 설치: `~/Applications/Receipt Dashboard.app` (화면 이름: 영수증 대시보드)
- 빌드 결과와 이 Mac용 ZIP: `work/macos/`
- 기존 설치가 있으면 `work/macos/previous-*.app`으로 보존한 뒤 교체합니다.
- 실행 환경은 기본 `$HOME/.receipt-calendar-matcher/venv/bin/python`입니다.
  다른 경로는 `--python`, 프로젝트는 `--project-root`로 지정합니다.
- 이 Mac의 기존 프로젝트와 Python 환경에 연결하는 앱입니다. 다른 Mac에서는
  프로젝트 설치와 개인 설정을 마친 뒤 해당 Mac에서 다시 빌드하세요.
- 영수증·DB·검토 상태·Invoice를 앱 안으로 복사하거나 초기화하지 않습니다.
  앱 업데이트와 실제 데이터 저장은 분리됩니다.
- 닫기 버튼으로 창을 닫아도 Dock에서 다시 열 수 있습니다. 앱 종료 후에도
  이미 시작한 로컬 서버는 기존 브라우저 실행 방식과 같이 동작합니다.
  Mac 재시작 후에는 앱을 열면 서버도 다시 시작됩니다. 로그인 자동 실행은 추가하지 않습니다.
- `보기 → 다시 연결` / `⌘R`로 연결을 다시 시도할 수 있습니다.
- 파일 선택, 확인 창, 파일 다운로드의 저장 위치 선택을 지원합니다.
- 삼성 Gmail 예약 확인은 앱과 별개의 승인된 채팅 자동화가 담당합니다.
- 실행 로그: `data/dashboard/app-launch.log`, 서버 로그: `data/dashboard/server.log`.
- 실행 경로가 들어간 `Runtime.plist`, 앱 번들, ZIP, 실제 화면은 공개 Git에 올리지 않습니다.
