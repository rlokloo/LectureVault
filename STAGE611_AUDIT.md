# Stage 6.1.1 — Lexicon Quality Hardening Audit

## 상태

**소스 패치와 합성 회귀 테스트 완료 / 사용자 실데이터·Windows acceptance 미확인.**
Stage 7 작업이 아니며, `stage6-pass` release 승인이 아니다.

기준 소스: 사용자가 제공한 `LectureVault_Upload.Zip`의 working tree.
입력 ZIP SHA-256: `6e9732b7a31789e2888c0047b8011012386bca126a7a065e4edfa10fe2d41371`.
업로드의 `__pycache__`와 실행 log는 검증 입력/배포 payload로 사용하지 않았다.
실제 교수 자료, production DB, 최신 lexicon JSON 및 raw transcript는 검토 환경에 제공되지 않았다.

## 사용자 로그에서 확인된 Stage 6.1 기준선

Package 0.10.0. 사용자 Windows 테스트: **63 passed / 0 skipped / 0 failed**.
Extractor `stage61-v1`. Build `lexbuild_0330ab958a1b40ed88e7dc7a39f79efe`.
Term 229, alias 10, evidence 619, visual analysis 2.
Input hash `42879f195b285f879547a9e761fc2722d2bbddd10a8431280b7cf1e9beac6f5d`.
동일 build 재실행에서 `reused=true` 및 동일 build PK/hash가 확인됐다.
이 값은 Stage 6.1 실측이며, Stage 6.1.1의 새 실데이터 값으로 재사용하지 않는다.
현재 lecture PRIMARY binding 상태와 Windows GUI acceptance는 이 로그만으로 확정하지 않는다.

## 소스에서 확인한 원인과 수정

| 영역 | 기존 코드의 동작 | Stage 6.1.1 수정 |
|---|---|---|
| Uppercase | `quality.py`의 ACRONYM 경로가 일부 제외어와 짧은 약어 빈도만 검사. 대문자 단어의 의미/관계는 확인하지 않음. | 기본 domain vocabulary 또는 과목별 명시적 검토로 standalone 약어를 허용. 반복 빈도만으로 미검토 약어를 승인하지 않음. |
| Alias 추출 | `extract.py`의 괄호 앞 regex가 개행을 포함하지 않고, 잘린 구를 약어와 그대로 연결. alias mapping은 동일 약어에 대해 마지막 target이 덮어씀. | bounded short/long character alignment, LF(SF)/SF(LF), 단일 줄바꿈 허용/빈 줄 경계 차단, 다중 long form 충돌 시 관계 보류. |
| Alias 검증 | router가 DB의 alias를 검증 없이 context boost/hint에 사용. | 실제 written definition 근거와 full long form을 재검증. 기존 DB의 잘못된 관계도 hint에서 차단. Vision만으로 관계 생성 불가. |
| Phrase | `_WORD_RE`로 source block 전체 token을 연결하여 문장·줄·표 셀 경계가 사라짐. | 문장, 줄, 괄호, 쉼표, 표 구분 경계를 넘는 일반 n-gram 생성 차단. 불완전한 일반 조각은 eligibility에서 제외. |
| Single word | domain 목록 밖의 단어도 resource_count 2 이상이면 통과. | 미검토 single word/entity를 frequency만으로 승인하지 않음. source에 실제 존재하는 과목별 reviewed term으로 복구 가능. |
| Morphology | 일반적인 trailing-s 제거로 단어 자체를 훼손할 수 있음. | 명시적이고 좁은 singular/plural family만 사용. series, bias, analysis, statistics, least squares를 임의 변형하지 않음. |
| PRIMARY | 가산점 방식이라 충분히 높은 corpus score가 사용자 선택을 뒤집을 수 있음. 다른 version에도 약한 PRIMARY 가산점. | PRIMARY가 최상위 정렬 tier. 선택하지 않은 version에 PRIMARY boost 없음. 동일 SHA의 등록 중복은 같은 내용으로 인식. |
| Pinned version | course build가 각 resource의 최신 version만 수집. | 해당 과목의 PRIMARY로 고정한 과거 version도 수집. resource 수와 독립 SHA-256 수를 별도 표시. |
| Budget | canonical마다 alias를 즉시 펼쳐 뒤쪽 선택 canonical이 최종 limit 밖으로 밀림. limit 0에서도 하나가 출력될 수 있음. | canonical-first 후 검증된 alias. selection/keyword/emission count 분리. 0/음수 limit은 0개. |
| Reasons/audit | 동일 `acronym_alias` reason 중복, 필터 탈락과 순위 탈락을 구분하기 어려움. | 중복 reason 제거, 실제 alias 보너스 분리, 품질/중복/순위/전달 단계별 audit. |
| Cache/version | 설정 라벨만으로 구현을 표시. 같은 초에 생성된 build 순서가 불명확. 이전 설정 build를 재사용해도 router는 다른 최신 생성 build를 읽을 수 있음. | 구현/정책/검토 설정 fingerprint, rowid tie-break, 관리용 active head로 재사용 build 활성화. 이전 artifact/term ID 보존. |

### Smoothing alias의 재현 범위

다음은 **실제 교수 자료가 아니라 합성 fixture**이다.

```text
Double Exponential
Smoothing (DES).
Triple Exponential
Smoothing (TES).
```

업로드된 기존 extractor는 위 입력을 `Smoothing -> DES, TES`로 추출했다.
수정 extractor는 `Double Exponential Smoothing -> DES`와 `Triple Exponential Smoothing -> TES`를 각각 추출했다.
단지 `Smoothing (DES)`만 있거나 서로 다른 PPTX shape를 뜻하는 빈 줄 경계가 있으면 long form을 추측하지 않고 관계를 보류한다.
따라서 실제 강의자료에서 같은 오류가 발생한 원인이 줄바꿈인지, 별도 shape인지, 다른 추출 경계인지는 새 audit의 source excerpt로 추가 확인해야 한다.

### 설계 참고

Schwartz, A. S., & Hearst, M. A. (2003), *A Simple Algorithm for Identifying Abbreviation Definitions in Biomedical Text*, Pacific Symposium on Biocomputing, 451–462.
이 구현은 short/long form character alignment라는 접근을 참고한 프로젝트 전용 보수적 변형이다.
원 논문의 알고리즘이나 평가치를 그대로 재현했다고 주장하지 않는다.
문자 대응과 source 내 정의 표기 역시 의미적 동의어 관계 또는 기술용어 중요도의 완전한 증명은 아니다.

## 변경 계약

- Package: **0.10.0 -> 0.10.1**.
- 실제 extractor implementation: **stage611-v1**.
- Acronym policy: **stage611-acronym-v1**.
- STT quality policy: **stage611-quality-v1**.
- SQLite schema: **v6 유지**. schema.py, GUI/recorder, STT backend, source ingestion/parser, Vision API 코드는 변경하지 않음.
- `config/app.yaml`과 `config/courses.yaml`은 적용기가 덮어쓰지 않음. 기존 extractor 라벨은 별도 fingerprint metadata로 보존.
- 선택적 과목 설정: `stt_lexicon.reviewed_terms`, `reviewed_acronyms`, `blocked_terms`.
- 기본 domain acronym 목록은 분야별 확장 가능한 휴리스틱이다. ML/LMS/EOD를 잘못된 약어라고 확정한 것이 아니며, 문맥 없이 확정하지 않기 위해 standalone 기본 hint에서는 보류한다.
- Broad 후보의 존재, STT eligibility, alias 관계, ranking, 실제 hint 전달은 별개로 기록한다.
- 일반 phrase를 전부 의미 분류하거나, 포함 관계에 있는 모든 phrase를 합치는 기능은 구현하지 않았다. 의미가 다른 짧은/긴 term은 과도하게 병합하지 않는다.
- `--force`/누락 artifact 복구도 과거 build의 term ID나 파일을 덮어쓰지 않는 새 build로 저장한다. 복구된 동일 build는 다시 재사용된다.
- active head는 lexicon 디렉터리의 관리용 mutable pointer이다. 이력의 생성 시각/본문은 수정하지 않음.

## 테스트 결과와 검증 범위

검증 환경은 **Linux / Python 3.13.5**이다. 사용자 환경의 Python 3.11 또는 Windows에서 실행한 결과가 아니다.
이 환경의 Python은 프로젝트 pyproject의 공식 범위 밖이므로 `pip install -e` 호환성을 입증하는 시험으로 해석하지 않는다.
동일 소스에 대한 `pytest`는 source path를 사용하여 실행했다.
Python 3.11 문법으로 전체 src/tests Python 파일 103개를 AST parse하는 검사는 통과했다. 이는 runtime/의존성 검증의 대체물이 아니다.

| 검증 | Passed | Skipped | Failed |
|---|---:|---:|---:|
| 사용자 Stage 6.1 Windows 로그 | 63 | 0 | 0 |
| 업로드한 0.10.0 소스의 이 환경 baseline | 62 | 1 | 0 |
| 수정 후 전체 application pytest | 122 | 1 | 0 |
| 새 Stage 6.1.1 회귀 case | 60 | 0 | 0 |

확인된 skip: `tests/test_recorder_gui.py:6`, `PySide6`를 import할 수 없음.
그 외 기존 62개 테스트는 유지했고 모두 통과했다. 테스트 파일의 기존 기대값을 낮추거나 기존 테스트를 제거하지 않았다.

추가 회귀는 uppercase false positives, standalone domain acronym 보존, course review, malformed phrase, 긴 long form 보존,
잘못된/충돌하는 alias, 신규 domain의 written abbreviation, Vision-only 생성 차단, canonical-first budget,
legacy alias의 context boost 차단, pinned/duplicate PRIMARY, 과도한 corpus score 방어,
source/정책/구현 fingerprint, 동일 입력 reuse, 활성 build 재선택, 기존 artifact와 raw sentinel 보존,
CLI audit export 및 overwrite 차단을 포함한다.

설치기 QA: **9 passed / 0 skipped / 0 failed**. 결과는 ZIP의 `validation/installer_pytest.txt`에 별도로 기록한다.
선검사 무변경, manifest 대상만 수정 및 바이트 단위 복구, idempotent 재적용, 사용자 소스 충돌 차단,
CRLF/LF 호환 및 원본 CRLF 복구, payload 변조 차단, 경로 이탈 차단, 패치 후 사용자 편집 보호,
symlink 이탈 차단을 검사했다. 모의 `.env`/DB/노트 sentinel은 변경되지 않았다.
전체 application pytest 집계에 설치기 QA를 합산하지 않는다.

**수행하지 않은 검증:** Windows native GUI, 실제 녹음 장치, PowerPoint COM, live STT/Vision API,
사용자 production DB migration/실행, 실제 TSDA의 새 keyword semantic acceptance, ASR WER/critical-term error 개선 평가.
새 의존성이나 API parameter/가격/model support 변경은 없다.

## 보호 및 배포

Incremental payload만 제공한다. 최신 repository 전체 snapshot이 아니다.
적용기는 수정 대상 파일에 대해 업로드 원본 비교, payload SHA-256 검사, 충돌 시 중단,
프로젝트 밖의 원본 바이트 백업 및 복구 명령을 제공한다. 적용 전/후 CRLF/LF는 동등하게 비교한다.
OS 강제 종료까지 포함하는 다중 파일 원자적 transaction을 보장한다고 주장하지 않는다.
데이터, 설정, 노트, API key를 재배포하지 않는다. 백업도 수정 대상 source/docs만 포함한다.

## 사용자 acceptance와 다음 단계

`APPLY_STAGE611.md`대로 버전/pytest -> binding list -> build 두 번 -> audit export 순서로 확인한다.
현재 W5 binding은 실제 L01 수업 자료로 간주하지 말고 사용자의 선택을 확인한다.
새 audit에는 문제 alias의 원문 주변 excerpt가 포함되므로 전체 교수 자료 없이도 다음 검토를 좁힐 수 있다.
PRIMARY 선택/해제 비교 및 Windows GUI 누적 첨부 acceptance를 추가 확인한다.
결과가 만족스러울 때만 Stage 6 전체의 PASS/commit/tag를 논의한다. **이 패치는 stage6-pass를 만들거나 push하지 않는다.**


## Overlay v2 portability fix
- User Windows/Python 3.11 run exposed a test-only `UnicodeDecodeError` because `Path.read_text()` / `write_text()` used the Windows locale (`cp949`) in the new Stage 6.1.1 test module.
- All text I/O in that test module now explicitly uses UTF-8.
- Production Stage 6.1.1 source already used explicit UTF-8 in the relevant config/cache/router/processor paths.
- Revalidation after the fix: 122 passed, 1 skipped, 0 failed in the available Linux environment; the skip is the existing PySide6 GUI import skip.
