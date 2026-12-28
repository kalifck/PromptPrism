import pytest

from farm.models import Job, Printer
from farm.queue.planner import plan
from farm.queue.states import change

GCODE = "G1 X60 E10 F600\n"


def test_states():
    job = Job("1", "Ann", GCODE)
    change(job, "printing")
    change(job, "done")
    with pytest.raises(ValueError):
        change(job, "queued")


def test_plan_uses_free_printers_and_due_dates():
    jobs = [Job("1", "Ann", GCODE), Job("2", "Bob", GCODE, due="2026-05-01"), Job("3", "Cem", GCODE, status="printing", printer="a")]
    assert plan(jobs, [Printer("a"), Printer("b")]) == {"2": "b"}
