import builtins
import io
import os
from typing import Any

import pytest

from farm.models import Job
from farm.store import jobs, spools

CASES = [(jobs, [Job("1", "Ann", "G28")], [Job("1", "Ann", "G28"), Job("2", "Bob", "G28")]), (spools, {"red": 1.0}, {"red": 1.0, "blue": 2.0})]


@pytest.mark.parametrize(("store", "old", "new"), CASES, ids=["jobs", "spools"])
def test_the_real_file_is_never_open_for_writing(tmp_path, monkeypatch, store, old, new):
    path = tmp_path / "data"
    store.save(path, old)
    written, real = [], io.open

    def watch(file, mode="r", *args, **kwargs):
        if set(mode) & set("wax+") and not isinstance(file, int):
            written.append(os.path.abspath(file))
        return real(file, mode, *args, **kwargs)

    monkeypatch.setattr(io, "open", watch)
    monkeypatch.setattr(builtins, "open", watch)
    store.save(path, new)
    monkeypatch.undo()
    assert os.path.abspath(path) not in written
    assert store.load(path) == new
    assert [p.name for p in tmp_path.iterdir()] == ["data"]


NOT_TEXT: Any = object()  # cannot be saved
FAILING = [(jobs, CASES[0][1], [Job("1", "Ann", "G28"), Job("2", NOT_TEXT, "G28")]), (spools, {"red": 1.0}, {"a": 1.0, "b": NOT_TEXT})]


@pytest.mark.parametrize(("store", "old", "bad"), FAILING, ids=["jobs", "spools"])
def test_a_failed_save_keeps_the_old_file(tmp_path, store, old, bad):
    store.save(tmp_path / "data", old)
    with pytest.raises(TypeError):
        store.save(tmp_path / "data", bad)
    assert store.load(tmp_path / "data") == old
