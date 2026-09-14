from pathlib import Path

from lecturevault.resources.selection import ResourceSelectionModel


def test_resource_selection_accumulates_across_batches_and_removes_explicitly(tmp_path: Path):
    first = tmp_path / "a" / "slide.pptx"
    second = tmp_path / "b" / "lab.ipynb"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_bytes(b"ppt")
    second.write_text("{}", encoding="utf-8")

    model = ResourceSelectionModel()
    assert len(model.add_paths([str(first)])) == 1
    assert len(model.add_paths([str(second)])) == 1
    assert model.paths() == (str(first.resolve()), str(second.resolve()))

    # Re-adding from another file-dialog operation does not clear or duplicate.
    assert model.add_paths([str(first)]) == ()
    assert len(model) == 2

    model.remove_paths([str(first)])
    assert model.paths() == (str(second.resolve()),)
    model.clear()
    assert model.paths() == ()
