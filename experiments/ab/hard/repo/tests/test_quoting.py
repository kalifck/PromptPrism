import pytest

from farm import api, config
from farm.models import Job
from farm.quoting.quote import build
from farm.reports.invoice import invoice

GCODE = "G1 X600 E1000 F600\n"


def test_quote_adds_up_the_parts():
    result = build(Job("1", "Ann", GCODE), config.load())
    assert [label for label, _ in result.lines] == ["Material", "Machine time", "Setup"]
    assert dict(result.lines)["Machine time"] == pytest.approx(2.5)
    assert result.total_cents == 309


def test_discounts():
    settings = config.load()
    settings["regulars"] = ["Ann"]
    labels = [label for label, _ in build(Job("1", "Ann", GCODE, copies=10), settings).lines]
    assert labels[-2:] == ["Discount bulk", "Discount loyal"]


def test_invoice_and_api_show_the_same_total():
    job = Job("1", "Ann", GCODE)
    assert invoice(job, config.load()).endswith("Total: 3.09")
    assert api.price(job, config.load())["total_cents"] == 309


def test_config_rejects_typos(tmp_path):
    path = tmp_path / "farm.json"
    path.write_text('{"discounts": ["bluk"]}')
    with pytest.raises(ValueError, match="bluk"):
        config.load(path)
