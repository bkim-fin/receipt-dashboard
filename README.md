# Receipt Dashboard / 영수증 대시보드

macOS에서 실행하는 로컬 영수증 수집·검토·Invoice 앱입니다. 원본 자료는 읽기 전용으로 취급하며, 사용자 수정·판단·업로드 상태를 보존합니다. GitHub에는 코드와 테스트만 저장합니다.

## Mac 앱으로 실행

독립 창과 Dock 아이콘이 있는 Mac 앱을 설치할 수 있습니다. 기존 데이터와 검토 상태를 그대로 사용합니다.

```bash
python3 macos/build.py --install
```

설치 후 `~/Applications/Receipt Dashboard.app`을 더블클릭하세요. 서버가 없으면 앱이 자동으로 시작합니다.
이 Mac의 기존 작업 폴더와 Python 환경에 연결하며, 앱 종료 후에도 진행 중인 로컬 처리는 유지합니다.
상세한 실행·업데이트·복구 방법은 [macos/README.md](macos/README.md)를 참고하세요.

## 주요 기능

- 월별 자료 수집, 사진 개수와 날짜별 달력, 단계별 진행률 및 Dext 검토 비율
- 자동 작성 완료 / 내가 확인할 것 / 자료 부족 분류
- 영수증 날짜 수정, 카드내역 재대조, 수정 패턴의 로컬 PKM 누적
- Apple Calendar 연동 및 출입국 일정에 근거한 출장 후보 표시
- 삼성카드 원문 메일·첨부 보존과 결정적 파서, KB 수동 파일 수집, 중복 방지 SQLite
- 최종 Dext Excel·확정 금액 등록 후 Word Invoice 생성
- 기존 Word/PDF 청구 기간을 검사하여 중복 Invoice 차단
- 최신 YYYY-MM 폴더의 가장 높은 BKdddd 양식을 복사하고, 작성일 기준 월 폴더에 저장

파일 존재와 발송 완료는 별도 상태입니다. Invoice 저장은 명시적 버튼 동작으로 실행되며 이메일 발송이나 Dext 제출은 자동으로 하지 않습니다.

## 설치 및 실행

macOS, Python 3.10 이상, Xcode Command Line Tools(Swift)가 필요합니다. 프로젝트는 다음 구조의 `text` 폴더로 복제합니다. Invoice 경로는 이 구조를 기준으로 탐색합니다.

```text
<자료 루트>/
  2026-06/                  # 월별 원본 영수증·카드내역
  invoice/YYYY-MM/          # 기존 Word/PDF Invoice
  Business_Receipts/
    Receipt_Drop/
    text/                   # 이 저장소
```

```bash
git clone https://github.com/bkim-fin/receipt-dashboard.git text
cd text
cp config.example.yaml config.yaml
# config.yaml의 receipt_drop_folder와 archive_root_folder를 실제 경로로 수정
python3 -m venv "$HOME/.receipt-calendar-matcher/venv"
"$HOME/.receipt-calendar-matcher/venv/bin/pip" install -r requirements-dev.txt
bash scripts/build_helpers.sh
bash scripts/dashboard.sh
```

접속: http://127.0.0.1:8769 . 공개 인터넷 서버가 아닌 로컬 앱입니다. Apple Calendar 권한은 실제 달력 연동 시 허용합니다. `RECEIPT_MATCHER_HOME`으로 런타임 위치를 바꿀 수 있습니다.

## 수집 및 선택 연동

```bash
bash scripts/collect.sh scan
# Gmail 수집 전, 연결된 계정과 같은 전용 수신 주소를 명시
export RECEIPT_GMAIL_ACCOUNT='your-receipts-account@example.com'
bash scripts/collect.sh mail --gmail-id MESSAGE_ID --raw-file /path/to/original.eml
```

Gmail 로그인·전체 검색·raw 다운로드는 승인된 외부 스케줄러/커넥터가 담당합니다. 이 저장소 설치만으로 예약 작업이 생성되지 않습니다. 메일 금액을 LLM으로 추출하지 않으며 미지원·암호화 형식은 검토 대상으로 남깁니다. KB 파일은 `inbox/kb/`에 넣습니다.

Obsidian은 선택 기능입니다. `pkm/obsidian-config.json`이 없으면 로컬 PKM만 사용합니다. 기존 Knowledge Kernel과의 연동에는 별도 설치된 `bora_kernel` 및 로컬 경로 설정이 필요합니다. 개인 vault와 설정은 Git에 포함하지 않습니다.

## 검증

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src "$HOME/.receipt-calendar-matcher/venv/bin/python" -m pytest tests -q
```

Obsidian 통합 테스트는 선택 의존성이 없으면 건너뜁니다. 설치되어 있다면 `RECEIPT_KERNEL_ROOT`를 지정합니다. 테스트 데이터는 임시 폴더에 생성하며 실제 영수증/Invoice 양식은 저장소에 포함하지 않습니다.

## 데이터 보존 및 Git 경계

`config.yaml`, `.env`, 인증 정보, `data/`, `archive/`, `inbox/`, `results/`, `pkm/`, `work/`, 실제 영수증·카드내역·Invoice는 제외됩니다. 기존 원본을 이동하거나 덮어쓰지 않으며 `.review.json`은 운영 데이터와 함께 보관합니다. 삭제된 Excel 행을 제외 판단으로 추정하지 않습니다.

기존 `MIGRATION.md`, `WORKFLOW.md`, `skill-backup/`과 launchd 예제는 이전 CLI 참조 자료입니다. 현재 대시보드 시작은 위 절차를 따르며, legacy watch·Google Sheets 쓰기·launchd는 별도 승인 없이 활성화하지 않습니다.

Invoice 작성 버튼은 새 파일을 저장한 뒤 Microsoft Word에서 열기를 요청합니다. 검토·수정이 끝나기 전까지 상태는 작성 중이며, Word 실행 실패 시 기존 파일을 다시 열 수 있습니다. 재열기는 파일을 생성하거나 덮어쓰지 않습니다.
