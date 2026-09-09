# Apply Stage 2 Patch

Run from Git Bash in the canonical repository:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
```

Extract `LectureVault_stage2_patch_v1.zip` **into this repository root**, preserving paths and allowing replacement of existing files.

Then run:

```bash
pip install -e ".[dev]"
pytest -ra
python -c "import lecturevault; print(lecturevault.__version__)"
lecturevault probe-input-devices
lecturevault gui
```

Expected package version:

```text
0.3.0
```

Do not create a new repository or a new virtual environment for this Stage.

After the Stage 2 hardware acceptance test passes:

```bash
git status
git add .
git status
git commit -m "Implement Stage 2 GUI recorder and device preflight"
git push origin main
git tag stage2-pass
git push origin stage2-pass
```

Do not tag `stage2-pass` before the real GUI recording test succeeds.
