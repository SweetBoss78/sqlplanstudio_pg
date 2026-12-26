# 내장 D2Coding 글꼴

- 글꼴: NAVER D2Coding 1.3.3 (Build 20260725), 일반 코딩용 빌드.
- 공식 배포: https://github.com/naver/d2-coding-font/releases/tag/VER1.3.3
- 원본 파일: 해당 태그의 fonts/ttf/D2Coding-Regular.ttf, fonts/ttf/D2Coding-Bold.ttf 및 OFL.txt.
- 내려받은 바이너리를 수정하지 않고 포함했다. 일반체와 굵은체 모두 cmap에 한글 완성형 11,172자를 포함함을 정적으로 확인했다.
- 라이선스: SIL Open Font License 1.1. 저작권 고지와 전체 라이선스는 동봉한 OFL.txt에 있다. 재배포 시 글꼴과 함께 유지한다.

SHA-256:

```text
D2Coding-Regular.ttf  c064f343b5cfc131f083377ba606b748f9b61a5bbd89708e4010b9066dff5a24
D2Coding-Bold.ttf     770afd3304d03924a05744335315f9dbb51f30870a3e24b05ffba9abd2f9400f
```

현재 앱은 시스템의 Consolas와 맑은 고딕을 사용하며 이 폴더의 D2Coding을 로드하지 않는다. 파일과 라이선스는 기존 내장 글꼴 자산으로 보관한다. 공통 apply_bundled_font 함수는 다른 도구에서 필요할 때 사용할 수 있다.

기존 폰트 파일 검사에는 개발 환경의 fontTools를 사용했다. 앱 실행에는 fontTools가 필요하지 않다. 실제 Qt 등록·렌더링 및 다른 OS에서의 실행은 아직 검증하지 않았다. 창 제목 표시줄 등 OS가 그리는 영역은 OS 글꼴을 사용할 수 있다.
