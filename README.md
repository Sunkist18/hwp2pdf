# 최민우

HWP / HWPX 문서를 PDF로 변환하는 Python CLI를 제작했습니다

---

- 입력: `.hwp`, `.hwpx`
- 출력: `.pdf`
- 한글과컴퓨터가 설치되지 않은 **headless 서버에서도 동작**

## 배경

로컬에서 모델을 돌려 문서를 분석하는 파이프라인을 구축하던 중, HWP 입력을 처리할 방법이 필요했다.

회사에서 쓰던 `pywin32` + 한컴 오피스 COM 자동화 경로는 결과 품질은 좋지만 **Windows 고정 + 유료 SW 설치 필수**라 서버 배포가 불가능하다.

공개된 HWP 오픈소스(`pyhwp`, `pyhwpx`, `hwp5html`, `python-hwp` 등)도 모두 확인했다. **사실상 전부 Windows COM / `pywin32` 기반이거나, COM을 쓰지 않는 경우 텍스트·구조 일부만 파싱하고 표·이미지가 손실된다.** LibreOffice `--convert-to pdf` 는 headless로 돌지만 한글 서체·표·이미지 깨짐이 잦다.

레이아웃과 폰트는 최종적으로 LLM이 텍스트로 읽으므로 큰 문제가 아니다. **치명적인 것은 이미지와 표가 깨지는 것** — 문서 의미 자체가 손실되기 때문.

실제로 기존 도구들에서 깨지던 **사내 문서(이미지·표 다수 포함)** 를 입력으로 테스트했고, 본 도구에서는 정상 변환되는 것을 확인했다.

## 의의

- **한컴 공식 렌더러 품질**: 렌더링 주체가 한컴 서버이므로 한컴 오피스 PDF 내보내기와 동일한 결과. 사실상 reference implementation.
- **이미지·표 보존 실전 검증**: 타 도구에서 깨지던 사내 문서로 변환 성공.
- **Windows 비의존**: Linux·macOS·Windows 공통 동작. Docker 탑재 가능.
- **추가 유료 SW 불요**: 한컴 오피스 설치 불필요. 개인 한컴독스 계정 하나로 동작.
- **RAG 친화적 출력**: 결과 PDF는 래스터화된 이미지가 아니라 텍스트 레이어를 포함한 진짜 PDF. 다운스트림에서 OCR 없이 바로 인덱싱 가능.
- **비대화형 CLI**: 배치·파이프라인에 바로 투입 가능. 예측 가능한 종료 코드.
- **HWP + HWPX 동시 지원.**

## 기존 해법 검토

| 방법 | 한컴 설치 | headless | 판단 |
| --- | --- | --- | --- |
| `pyhwp`, `pyhwpx` 계열 | 필수 (Windows COM 자동화) | 불가 | 탈락 |
| `hwp5html`, `python-hwp` 등 COM 미사용 OSS | 불필요 | 가능 | 텍스트·구조 일부만, 표·이미지 손실 |
| `pywin32` + 한컴 오피스 COM | **필수 (유료 SW)** | **Windows 전용** | 배포 제약으로 탈락 |
| LibreOffice `--convert-to pdf` | 불필요 | 가능 | 표·이미지·한글 서체 깨짐 |
| 한컴독스 웹 서비스 역이용 | 불필요 | 검증 필요 | **채택 후보** |

한컴독스는 한컴이 공식 운영하는 웹 HWP 편집기이며, 서버가 렌더링을 책임지고 "PDF로 내보내기" 기능을 제공한다. 

웹 UI가 호출하는 API를 사용한다면? 한컴독스 공식 **Chrome 확장 프로그램** 소스를 분석

| 기능 | Method | URL |
| --- | --- | --- |
| 사용자 확인 | GET | `/mydrive/mobile/getUserInfo` |
| 업로드 | POST | `/mydrive/mobile/uploadFid?fid=m:0&name=<file>` |
| 오픈 URL | GET | `/mydrive/mobile/v2/remoteUrl?fileId=<id>&openType=WebOffice` |

인증은 `session_id` 쿠키 값을 `x-zeropc-mapi-sid` 헤더로 전달하는 방식.

확장 소스에는 업로드 기능까지만 있다. **PDF 내보내기 로직이 없다.** 
이는 확장이 아니라 웹 편집기 페이지(`webhwp.hancomdocs.com`) 내부에서 일어나는 동작임을 확인.

브라우저에서 실제 변환을 한 번 수행하고 DevTools Network 덤프로 호출 체인을 재구성했다.

### 발견한 엔드포인트

```
GET /webhwp/handler/convert/<docId>?docName=<>&userSession=<>&fileExt=pdf
    → {"resultCode": 200, "revision": <n>}

GET /webhwp/handler/download/<docId>/<file>?revision=<n>&...
    → PDF binary
```

### Python에서 동일 파라미터로 호출

```json
{"resultCode": 511, "resultMessage": "download failed : revision -1"}
```

실패. `revision = -1` 이 핵심 단서.

## OT Engine으로 인한 이슈

한컴독스 편집기는 단순 변환기가 아니라 **OT(Operational Transformation) 기반 실시간 협업 편집 엔진**을 사용한다. 
구조적으로 구글 Docs와 동일하다.

### 동작 순서

```
브라우저 편집기 로드
   ↓
WebSocket으로 OT 서버 접속
   ↓
문서 스냅샷 수신 → revision 0 확정
   ↓
(이 시점부터만) convert 엔드포인트가 유효한 revision 반환
   ↓
download 엔드포인트가 PDF 생성
```

**OT 세션 없이 호출하면 서버는 "문서가 로드되어 있지 않음"으로 판단하고 `revision: -1` 을 돌려준다.** 

### 판단

순수 API를 고집하려면 `hwpApp.js`(난독화)에 들어있는 `connectOtEngine` 을 Python으로 재구현해야 한다.

따라서 Path A를 포기하고 다른 전략으로 전환한다.

## Playwright 하이브리드

Playwright의 `page.request`는 브라우저 컨텍스트의 쿠키·세션을 공유하면서 HTTP 요청을 직접 보낼 수 있다. 

### 최종 파이프라인

```
1. httpx  → /mobile/getUserInfo        세션 검증
2. httpx  → /mobile/uploadFid          HWP 업로드
3. httpx  → /mobile/v2/remoteUrl       편집기 오픈 URL 획득
4. Playwright Chromium 기동
   ├─ 세션 쿠키 주입 (session_id, access_token)
   ├─ 편집기 URL 이동 → 리다이렉트 체인 자동 처리
   ├─ OT 엔진 자동 접속 (브라우저 책임)
   ├─ page.request.get(convert)   polling, revision ≥ 0 대기
   └─ page.request.get(download)  PDF 바이트 수신
5. 로컬 파일로 저장
```

### OT 로드 완료 판정

DOM 셀렉터나 UI 메뉴 클릭에 의존하지 않고 convert 엔드포인트 자체를 polling 하여 
`resultCode == 200 AND revision >= 0` 이 되는 시점을 기다린다. 

리소스 비용 차이는 있지만, **"한컴 설치 없이 한컴 품질"** 이라는 요구를 만족하는 경로는 Path B 뿐이다.

## 최종 구조

```
hwp2pdf/
├── pyproject.toml          # typer, httpx, python-dotenv, rich, playwright
├── .env.example            # HANCOMDOCS_SESSION_ID, HANCOMDOCS_ACCESS_TOKEN
└── src/hwp2pdf/
    ├── cli.py              # Typer CLI 엔트리
    ├── config.py           # .env 로딩
    ├── client.py           # 한컴독스 REST 래퍼 (httpx)
    ├── pdf_export.py       # Playwright 기반 변환 로직
    └── errors.py
```

## 실행 결과

```
$ hwp2pdf sample.hwp -o sample.pdf
1/4 세션 확인 중...
       로그인됨: 42283403
2/4 업로드 중: sample.hwp
       업로드 완료 (fileId=m:0:1758118176)
3/4 에디터 세션 요청
4/4 헤드리스 브라우저로 PDF 변환 → 출력: sample.pdf
       브라우저 → 에디터 URL 이동
       에디터 로드 완료 — 문서 OT 동기화 대기
       변환 완료 (revision=0) — PDF 다운로드
완료: sample.pdf
```

- 입력: 39 KB `sample.hwp`
- 출력: 83 KB `sample.pdf` (`%PDF-1.5`)
- 레이아웃: 한컴 공식 렌더러 기준, 원본 동일
- **인증**: 한컴독스 개인 계정 세션 쿠키를 `.env` 에 평문 저장. (MVP 범위)