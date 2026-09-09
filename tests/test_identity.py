from datetime import date

import pytest

from lecturevault.identity import make_lecture_id


def test_make_lecture_id():
    assert (
        make_lecture_id("tsda", "2026F", date(2026, 9, 9), 4)
        == "TSDA-2026F-20260909-L04"
    )


def test_make_lecture_id_rejects_bad_sequence():
    with pytest.raises(ValueError):
        make_lecture_id("TSDA", "2026F", date(2026, 9, 9), 0)
