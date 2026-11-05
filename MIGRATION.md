# Migration Guide

이 프로젝트를 다른 Mac에서 다시 쓰기 위한 복구 절차입니다.

## 전제

새 Mac에 아래가 필요합니다.

- Google Drive for desktop
- `receipts@example.com` 계정으로 Google Drive 동기화
- Apple Calendar에 Google Calendar 동기화
- Xcode Command Line Tools
- Python 3

Xcode Command Line Tools가 없으면 터미널에서 먼저 실행하세요.

```bash
xcode-select --install
```

## 1. Google Drive 동기화 확인

Finder에서 아래 폴더가 보이는지 확인합니다.

```text
Google Drive > 내 드라이브 > Business_Receipts
```

이 안에 다음 폴더/파일이 있어야 합니다.

```text
Receipt_Drop/
receipt-calendar-matcher/
receipt_test_results.csv
receipt_test_summary.md
receipt_event_filter_comparison.csv
```

## 2. 프로젝트 폴더로 이동

터미널에서 `receipt-calendar-matcher` 폴더로 이동합니다.

가장 쉬운 방법:

```bash
cd "$HOME/내 드라이브/Business_Receipts/receipt-calendar-matcher"
```

만약 위 경로가 없으면 Finder에서 `receipt-calendar-matcher` 폴더를 터미널 창으로 드래그해서 `cd ` 뒤에 붙이면 됩니다.

## 3. 새 Mac 초기화

아래 한 줄을 실행합니다.

```bash
bash scripts/bootstrap_new_mac.sh
```

이 스크립트가 하는 일:

- 현재 Mac의 Google Drive 경로에 맞게 `config.yaml` 수정
- 로컬 런타임 `$HOME/.receipt-calendar-matcher/venv` 새로 생성
- Python 의존성 설치
- 로컬 패키지 설치
- macOS Vision OCR helper 빌드
- Apple Calendar helper 빌드
- 테스트 실행

## 4. 로컬 테스트

```bash
source "$HOME/.receipt-calendar-matcher/venv/bin/activate"
receipt-calendar-matcher run-local
```

또는 activation 없이:

```bash
bash scripts/run_local.sh
```

결과는 아래에 생성됩니다.

```text
Business_Receipts/receipt-calendar-matcher/.state/local_results.csv
```

사람이 보기 쉬운 공유용 결과는 필요할 때 아래 파일로 복사하면 됩니다.

```bash
cp .state/local_results.csv ../receipt_test_results.csv
```

## 5. 권한

처음 실행할 때 macOS가 권한을 물어볼 수 있습니다.

- Calendar 접근 권한 허용
- Google Drive 파일 접근 권한 허용

거부하면 Calendar matching이나 OCR이 실패할 수 있습니다.

## 6. Google Sheet 연동은 나중 단계

현재 테스트는 Google Sheet 없이 `run-local`로 충분합니다.

Google Sheet까지 붙일 때만 아래 파일이 필요합니다.

```text
credentials/google_oauth_client.json
```

그 뒤:

```bash
receipt-calendar-matcher init-sheet
receipt-calendar-matcher run-once
```

## 현재 기준 규칙

매칭 후보에서 제외하는 일정:

- 개인 일정
- 운동/악기
- 생리기간 `PO`
- virtual call
- weekly/whitelabel/broker/leverage/webinar 류 온라인콜

매칭 후보에 남기는 일정:

- 사람 만나는 일정
- 토론/미팅
- 점심/커피챗
- 편집자/기자/파트너 미팅
