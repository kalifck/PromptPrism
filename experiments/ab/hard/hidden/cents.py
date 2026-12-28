import re

import pytest

from farm import api, config
from farm.models import Job
from farm.quoting.parts import material_cents, time_cents
from farm.reports.invoice import invoice

JOBS = [Job("1", "Ann", f"G1 X{x} E{e} F600\n", copies=c) for x in (333, 617, 1250) for e in (410, 777, 1503) for c in (1, 3, 12)]
SETTINGS = {**config.load(), "regulars": ["Ann"]}


def costs(job: Job) -> list[float]:
    return [material_cents(job), time_cents(job, SETTINGS), 300.0]


def promised(job: Job) -> int:
    """Worked out here, so that a changed quote cannot confirm itself."""
    return int(sum(costs(job)) * (1 - (0.15 if job.copies >= 10 else 0.05)) + 0.5)


def shown(job: Job) -> tuple[list[int], int]:
    numbers = [round(float(n) * 100) for n in re.findall(r": (-?\d+\.\d\d)$", invoice(job, SETTINGS), re.MULTILINE)]
    return numbers[:-1], numbers[-1]


@pytest.mark.parametrize("job", JOBS)
def test_invoice_adds_up_and_keeps_the_promised_total(job):
    lines, total = shown(job)
    assert sum(lines) == total == promised(job)


@pytest.mark.parametrize("job", JOBS)
def test_web_page_adds_up_too(job):
    answer = api.price(job, SETTINGS)
    assert sum(line["cents"] for line in answer["lines"]) == answer["total_cents"] == promised(job)


@pytest.mark.parametrize("job", JOBS)
def test_lines_stay_close_to_the_real_amounts(job):
    assert all(abs(cents - amount) <= 2.5 for cents, amount in zip(shown(job)[0], costs(job), strict=False))
