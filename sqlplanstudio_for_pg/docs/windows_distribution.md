# Windows 폴더형 배포

## 빌드

프로젝트 루트에서 가상환경을 준비하고 다음을 실행한다.

```powershell
.\.venv\Scripts\python.exe -m pip install -r sqlplanstudio_for_pg/requirements.txt
.\.venv\Scripts\python.exe -m pip install -r packaging/requirements-build.txt
.\build_tuningbooster.bat
```

결과는 `dist/tuningbooster_pg_v<버전>/tuningbooster_pg_v<버전>.exe`이며, 검사 후 `dist/tuningbooster_pg_v<버전>.zip`도 만든다.
버전은 `sqlplanstudio_for_pg/product.py`의 `VERSION`을 사용하며 EXE 파일 속성에도 기록한다.
ZIP 전체를 전달한다. EXE만 복사하면 실행되지 않는다. 사용자는 Python을 설치할 필요가 없다.
Windows x64용이며 Qt WebEngine은 Microsoft Visual C++ 2015–2022 재배포 패키지(x64)가 필요하다.

## 개인 데이터 제외

`TuningBooster.spec`는 허용된 이미지·언어·테마·기본 샘플·체크리스트·프롬프트만 수집한다.
DB/AI 프로필 JSON, 개인 UI 설정, 환경변수 파일, 실행 로그, 모니터링 로그, 대화 기록,
개인 보고서 및 문서 백업은 배포하지 않는다. Windows 자격증명도 내보내지 않는다.

기본정보 양식은 빌드 중 별도 사본을 만들고 요청자·튜너·업무/모듈·SQL MAP ID·스키마 등의
개인 기본값을 비운다. 개발 폴더의 설정·양식 원본은 변경하지 않는다.

샘플 SQL의 예제 스키마명 및 노션의 공개 규칙·SQL 예제는 제품 리소스로 포함한다.

## 실행 후 데이터

EXE에서는 `%LOCALAPPDATA%\DBForge\SQLPlanStudio`를 사용한다.

- `db_connections.json`, `ai_profiles.json`: 사용자가 새로 등록하는 프로필 및 자격증명 참조
- `ui_settings.json`: 사용자 언어·테마·폰트·열 설정
- `resources/`: 최초 실행 때 복사하는 수정 가능한 양식·체크리스트·샘플·프롬프트
- `logs/sql_execution/`: 사용자가 실행한 SQL의 날짜별 이력

비밀번호/API 키는 해당 Windows 사용자의 자격증명 관리자에 저장한다.
업데이트는 배포 폴더를 교체하며, 위 사용자 데이터 폴더를 덮어쓰거나 삭제하지 않는다.
기본 리소스 변경은 기존 사용자 수정본을 자동으로 덮어쓰지 않는다.
개발 모드(`python -m sqlplanstudio_for_pg`)는 기존 소스 폴더의 설정과 로그 경로를 유지한다.

## 확인 범위

빌드 배치 파일은 빌드 후 `verify_sqlplanstudio_distribution.py`로 EXE·핵심 리소스·WebEngine 프로세스,
금지된 개인 파일 미포함 및 양식 기본값을 확인한다. 파일별 해시는 `dist/tuningbooster_pg_v<버전>-manifest.json`에 기록한다.
`packaging/privacy_check.py`는 배포 파일과 EXE 안의 코드에 이 PC의 DB 접속정보·API 키·계정명 등이 있는지 대조하고, 발견하면 ZIP을 만들지 않고 중단한다.
추가로 막을 단어는 `packaging/private_words.txt`에 한 줄씩 적는다. 이 파일은 배포하지 않는다.
이 검사는 실제 프로그램 실행이나 DB·AI 호출을 하지 않는다.
