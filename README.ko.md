# Tuning Booster for PostgreSQL

> **SQL Plan Studio**에서 이름이 바뀌었습니다. 기존 설정과 기록은 그대로 사용할 수 있습니다.

[English](README.md) | 한국어

현업 SQL 튜너가 자신의 일을 줄이려고 AI로 직접 만든 PostgreSQL 튜닝 도구입니다.

- 측정, 분석, 비교, 결과서 작성처럼 튜너가 반복하는 작업을 줄여 줍니다.
- AI가 더 빠른 SQL을 찾아 측정까지 해 주지만, 판단은 튜너가 합니다.
- AI 없이도 쓸 수 있고, AI를 연결하면 SQL 점검과 변경, 튜닝이 더 편해집니다.

## 주요 기능

- **실행계획 분석:** 시간과 Buffers를 많이 쓰는 구간을 표와 그래프로 찾습니다.
- **AI 튜닝:** AI가 SQL을 바꿔 실제로 실행해 보고, 결과가 같으면서 더 빠른 SQL을 추천합니다. 필요하면 인덱스도 제안하지만 만들지는 않습니다.
- **AI SQL 점검:** SQL 작성 시 지켜야 할 30개 항목을 점검합니다.
- **AI SQL 변경:** 튜닝 기법을 골라 SQL을 바꾸고, 전후를 비교한 뒤 적용합니다.
- **오브젝트 분석:** 테이블 통계, 인덱스, 컬럼 사용 현황, Access Path를 보여줍니다.
- **튜닝 결과서:** 개선전과 개선후를 비교한 결과서를 만듭니다.

## 화면

샘플 DB에서 찍은 영어 화면입니다. 한국어, 일본어, 중국어 화면도 지원합니다.

**실행계획 분석** - 실행계획 왼쪽에 단계별 시간과 Buffers 비중을 표시합니다.

![Execution plan with time and buffer share per step](docs/images/execution_plan.png)

**실행계획 그래프** - 처리 순서를 그림으로 보여줍니다. 부하가 큰 단계는 색이 진하고, 행이 많을수록 선이 굵습니다.

![Execution plan drawn as a graph](docs/images/plan_graph.png)

**개선전·개선후 비교** - 등록한 두 SQL과 실행계획을 나란히 보여줍니다.

![Before and after comparison of SQL and execution plans](docs/images/before_after.png)

**AI SQL 튜닝** - AI가 SQL을 바꿔 실제로 실행하고, 시간과 결과를 원본과 비교합니다.

![Original SQL and the faster SQL recommended by AI](docs/images/ai_tuning.png)

**AI SQL 변경** - AI를 활용해 SQL을 재작성합니다.

![Original SQL and rewritten SQL side by side](docs/images/sql_rewrite.png)

**Access Path** - 실행된 SQL들을 파싱해 Access path를 분석합니다.

![Search conditions and matching indexes for a table](docs/images/access_path.png)

## 설치 (Windows x64)

1. [최신 버전 다운로드](../../releases/latest)에서 `tuningbooster_pg_v….zip`을 받습니다.
2. ZIP을 폴더째 풉니다. EXE만 따로 옮기면 실행되지 않습니다.
3. 폴더 안의 `tuningbooster_pg_v….exe`를 실행합니다. Python은 설치하지 않아도 됩니다.

서명하지 않은 프로그램이라 "Windows의 PC 보호" 창이 나올 수 있습니다. 이 페이지에서 받은 파일이라면 `추가 정보 → 실행`을 누르세요.

## AI 기능을 쓰려면

프로그램은 무료이지만 **AI 사용료는 포함되어 있지 않습니다.** AI 기능을 쓰려면 아래 둘 중 하나를 각자 준비해야 합니다.

- **유료 구독:** ChatGPT 또는 Claude를 구독하고, PC에 Codex CLI 또는 Claude Code를 설치해 로그인합니다.
- **API 키:** OpenAI(GPT), Claude, Gemini, DeepSeek 중 한 곳에서 API 키를 발급받아 등록합니다. 쓴 만큼 요금이 나옵니다.

AI 튜닝, AI SQL 점검, AI SQL 변경처럼 AI가 들어가는 기능에만 필요합니다. 실행계획 분석, 오브젝트 조회, 튜닝 결과서 만들기는 AI 없이도 사용할 수 있습니다.

## 사용 전에 알아두세요

- **Analyze와 AI 튜닝은 SQL을 실제로 실행합니다.** 운영 DB에서는 주의하세요.
- **AI 기능을 쓰면** SQL, 실행계획, 테이블 정보가 직접 등록한 AI 서비스로 전송됩니다.
- **비밀번호와 API 키**는 Windows 자격 증명 관리자에 저장됩니다.
- **실행 기록**에는 SQL, DB 주소, 계정명이 암호화되지 않은 상태로 남습니다. 폴더를 공유할 때 주의하세요.
- 설정과 기록 위치: `%LOCALAPPDATA%\DBForge\SQLPlanStudio`

## 소스에서 실행하기

Python 3.14가 필요합니다.

```
setup_tuningbooster.bat
run_tuningbooster.bat
```

실행 파일을 만드는 방법은 [windows_distribution.md](sqlplanstudio_for_pg/docs/windows_distribution.md)를 참고하세요.

## 라이선스

Copyright (C) 2026-2027 Sweet Data Story

이 프로그램은 [GNU GPL 버전 3](LICENSE)으로 배포하는 자유 소프트웨어이며, 어떠한 보증도 하지 않습니다.
함께 사용한 구성 요소는 [THIRD_PARTY_NOTICES.md](packaging/THIRD_PARTY_NOTICES.md)에 있습니다.

## 문의

sweetdatastory@gmail.com · https://sweetdatastory.oopy.io
