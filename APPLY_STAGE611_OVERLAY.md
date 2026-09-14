# Stage 6.1.1 Overlay Patch v2

This v2 packaging fixes Windows test portability by making all text I/O in `tests/test_stage611_quality_hardening.py` explicitly UTF-8. Production Stage 6.1.1 code is unchanged from v1; package version remains `0.10.1`.

# Stage 6.1.1 — Overlay 패치 적용 및 검증

대상: 현재 LectureVault 0.10.0 working tree.
패치: `LectureVault_stage611_overlay_patch_v1.zip`.
적용 후 package version: **0.10.1**. 구현 extractor version: **stage611-v1**.
DB schema: **v6 유지**.

이 ZIP은 프로젝트 루트에 그대로 덮어쓰는 overlay patch다. 별도 installer는 사용하지 않는다.

## 1. 적용

1. 안전을 위해 현재 변경사항을 먼저 확인한다.

```bash
cd /c/Users/kimjy/Desktop/LectureVault
git status --short
```

2. ZIP의 내용을 프로젝트 루트에 덮어쓴다.

Windows Explorer를 사용할 경우 `LectureVault_stage611_overlay_patch_v1.zip`의 **내용물**을
`C:\Users\kimjy\Desktop\LectureVault`에 복사하고 기존 파일 덮어쓰기를 허용한다.

Git Bash만 사용할 경우:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
python -m zipfile -e "$HOME/Downloads/LectureVault_stage611_overlay_patch_v1.zip" ../LectureVault_stage611_overlay_patch_v1
cp -a ../LectureVault_stage611_overlay_patch_v1/. .
```

이 패치는 `src/`, `tests/`, `pyproject.toml` 및 Stage 6.1.1 문서만 포함한다.
`config/app.yaml`, `config/courses.yaml`, `.env`, `.git`, `.venv`, `data/`, 강의자료, transcript, Obsidian vault는 덮어쓰지 않는다.

## 2. 설치 및 자동 테스트

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
python -m pip install -e ".[dev]"
python -c "import sys, lecturevault; print(sys.version); print(lecturevault.__version__)"
pytest -ra
```

예상 package version은 `0.10.1`이다. 실제 Windows/Python 3.11 테스트 결과를 기준으로 판정한다.

## 3. binding, 새 build, cache reuse 확인

```bash
lecturevault list-lecture-resources \
  --lecture-id TSDA-2026F-20260910-L01

lecturevault build-lexicon \
  --course TSDA \
  --term 2026F

lecturevault build-lexicon \
  --course TSDA \
  --term 2026F
```

첫 Stage 6.1.1 빌드는 Stage 6.1과 다른 fingerprint를 생성해야 하며,
동일 입력으로 두 번째 실행 시 같은 `build_pk`/`input_hash`와 `reused=true`가 나와야 한다.

## 4. keyword audit

```bash
lecturevault lexicon-keywords \
  --course TSDA \
  --term 2026F \
  --lecture-id TSDA-2026F-20260910-L01 \
  --limit 40 \
  --keyword-limit 40 \
  --audit-json "logs/stage611_keyword_audit_$(date +%Y%m%d_%H%M%S).json"
```

확인할 핵심은 `ANALYSIS/CLASS/VALUES` 같은 false acronym, `Smoothing -> DES,TES` 같은 잘못된 alias,
malformed phrase, PRIMARY 우선순위, canonical/alias keyword budget, rejection/ranking audit다.

`score`는 heuristic priority이며 정확도나 확률이 아니다.

## 5. 다음 검토에 필요한 결과

다음을 제공하면 된다.
- `python -c "import lecturevault; print(lecturevault.__version__)"`
- `pytest -ra`
- `list-lecture-resources` 출력
- 두 번의 `build-lexicon` 출력
- 생성된 `stage611_keyword_audit_*.json`

실데이터 품질 검증 전에는 `stage6-pass` tag를 만들지 않고 Stage 7로 넘어가지 않는다.
