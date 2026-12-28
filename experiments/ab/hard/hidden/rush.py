import json

import pytest

from farm import api, config
from farm.models import Job
from farm.queue.priority import in_order
from farm.quoting.cache import quote
from farm.reports.export import export_csv
from farm.reports.invoice import invoice
from farm.store import jobs as store

GCODE = "G1 X6000 E9000 F600\n"


def test_price_comes_after_discounts():
    normal, rush = Job("1", "Ann", GCODE, copies=10), Job("1", "Ann", GCODE, copies=10, rush=True)
    before, after = quote(normal, config.load()), quote(rush, config.load())
    assert after.total_cents == pytest.approx(before.total_cents * 1.25, abs=1)
    assert quote(normal, config.load()).total_cents == before.total_cents
    assert "\nRush: " in invoice(rush, config.load()) and "Rush" not in invoice(normal, config.load())


def test_rush_goes_first():
    listed = [Job("1", "a", "", due="2026-01-01"), Job("2", "a", "", rush=True), Job("3", "a", "", due="2026-01-02", rush=True)]
    assert [j.id for j in in_order(listed)] == ["3", "2", "1"]


def test_saved_and_old_jobs(tmp_path):
    path = tmp_path / "jobs"
    store.save(path, [Job("1", "Ann", GCODE, rush=True), Job("2", "Bob", GCODE)])
    assert [j.rush for j in store.load(path)] == [True, False]
    path.write_text(json.dumps({"id": "1", "customer": "Ann", "gcode": "", "material": "PLA", "copies": 1, "status": "queued"}) + "\n")
    assert store.load(path)[0].rush is False


def test_api_and_accounting():
    jobs: list[Job] = []
    api.add(jobs, {"id": "1", "customer": "Ann", "gcode": GCODE, "rush": True})
    api.add(jobs, {"id": "2", "customer": "Ann", "gcode": GCODE})
    assert [j.rush for j in jobs] == [True, False]
    assert export_csv(jobs, config.load()).startswith("id,customer,status,material,copies,total")
