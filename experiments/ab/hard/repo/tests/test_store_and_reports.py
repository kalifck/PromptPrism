from farm import config
from farm.cli import run
from farm.models import Job
from farm.notify.registry import notify
from farm.reports.daily import daily
from farm.reports.export import export_csv
from farm.store import jobs, spools

GCODE = "G1 X600 E1000 F600\n"


def test_jobs_round_trip(tmp_path):
    saved = [Job("1", "Ann", GCODE, "PETG", 2, due="2026-05-01"), Job("2", "Bob", GCODE)]
    jobs.save(tmp_path / "jobs", saved)
    assert jobs.load(tmp_path / "jobs") == saved


def test_spools(tmp_path):
    spools.save(tmp_path / "s", spools.use({"red": 100.0}, "red", 40))
    assert spools.load(tmp_path / "s") == {"red": 60.0} and spools.load(tmp_path / "none") == {}


def test_reports():
    listed = [Job("1", "Ann", GCODE), Job("2", "Bob", GCODE, status="failed")]
    assert daily(listed, config.load()) == "1 queued: Ann\n2 failed: Bob\nWork left: 0h 01m\nOrder value: 3.09"
    assert export_csv(listed, config.load()).splitlines()[1:] == ["1,Ann,queued,PLA,1,3.09", "2,Bob,failed,PLA,1,0.00"]


def test_messages():
    outbox: list[str] = []
    notify(Job("7", "Ann", "", phone="555"), "Your print is ready to be picked up at the counter.", config.load(), outbox)
    assert outbox == ["email to Ann: Job 7. Your print is ready to be picked up at the counter.", "sms to 555: 7: Your print is ready to be picked u..."]


def test_command_line(tmp_path):
    path = tmp_path / "jobs"
    jobs.save(path, [Job("1", "Ann", GCODE)])
    assert run([str(path), "start", "1"]) == "1 printing"
    assert jobs.load(path)[0].status == "printing"
