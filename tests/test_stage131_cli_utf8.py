from __future__ import annotations

import io
import sys

from lecturevault.app import _configure_cli_stdio_utf8


def test_stage131_cli_reconfigures_legacy_windows_text_streams_to_utf8(monkeypatch):
    stdout_bytes = io.BytesIO()
    stderr_bytes = io.BytesIO()
    stdout = io.TextIOWrapper(stdout_bytes, encoding="cp949", newline="")
    stderr = io.TextIOWrapper(stderr_bytes, encoding="cp949", newline="")
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)

    _configure_cli_stdio_utf8()

    assert stdout.encoding.lower().replace("-", "") == "utf8"
    assert stderr.encoding.lower().replace("-", "") == "utf8"

    print("components—level, trend, seasonality · 잔차")
    stdout.flush()
    assert stdout_bytes.getvalue().decode("utf-8") == "components—level, trend, seasonality · 잔차\n"
