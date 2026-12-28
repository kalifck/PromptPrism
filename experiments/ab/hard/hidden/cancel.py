import pytest

from farm import config
from farm.cli import run
from farm.models import Job, Printer
from farm.queue.planner import plan, seconds_left
from farm.reports.customers import open_balance
from farm.reports.daily import daily
from farm.reports.export import export_csv
from farm.store import jobs as store

GCODE = "G1 X60 E1000 F600\n"


def cancelled() -> Job:
    return Job("1", "Ann", GCODE, status="cancelled", printer="a")


@pytest.mark.parametrize(("status", "works"), [("queued", True), ("printing", True), ("done", False), ("failed", False)])
def test_command(tmp_path, status, works):
    path = tmp_path / "jobs"
    store.save(path, [Job("1", "Ann", GCODE, status=status)])
    if works:
        run([str(path), "cancel", "1"])
        assert store.load(path)[0].status == "cancelled"
    else:
        with pytest.raises((ValueError, SystemExit)):
            run([str(path), "cancel", "1"])
        assert store.load(path)[0].status == status


def test_does_not_block_the_printer_or_the_plan():
    assert plan([cancelled(), Job("2", "Bob", GCODE)], [Printer("a")]) == {"2": "a"}
    assert seconds_left([cancelled()]) == 0


def test_is_not_billed():
    settings = config.load()
    assert open_balance([cancelled()], "Ann", settings) == 0
    assert daily([cancelled()], settings).endswith("Order value: 0.00")
    assert export_csv([cancelled()], settings).splitlines()[1] == "1,Ann,cancelled,PLA,1,0.00"
