"""Eight harder tasks in a bigger project. Each one touches places that the request does not list.

Whatever the hidden checks ask for follows from the request or from the project's own docs. See tasks.py for the edit format.
"""

from __future__ import annotations

from tasks import Edit, Task  # type: ignore[import-not-found]

PARSER, EST, QUOTE, CONFIG = "farm/gcode/parser.py", "farm/gcode/estimate.py", "farm/quoting/quote.py", "farm/config.py"
PRICES, JOBS, SPOOLS, PLANNER = "farm/quoting/discounts.py", "farm/store/jobs.py", "farm/store/spools.py", "farm/queue/planner.py"
STATES, CLI, REGISTRY, DAILY = "farm/queue/states.py", "farm/cli.py", "farm/notify/registry.py", "farm/reports/daily.py"
API, INVOICE, REPORT_TEST, QUOTE_TEST = "farm/api.py", "farm/reports/invoice.py", "tests/test_store_and_reports.py", "tests/test_quoting.py"
PARSE_LOOP = "    for line in text.splitlines():\n        command = parse_line(line)\n        if command:\n            yield command\n"
FILAMENT_LOOP = '    total = last = 0.0\n    for command in parse(text):\n        if "E" not in command.args:\n            continue\n        if command.code in MOVES:\n'

INCH_PARSER: tuple[Edit, ...] = ((PARSER, PARSE_LOOP, '''    scale = 1.0
    for line in text.splitlines():
        command = parse_line(line)
        if not command:
            continue
        if command.code in ("G20", "G21"):
            scale = 25.4 if command.code == "G20" else 1.0
        elif command.code in (*MOVES, "G92"):
            command = Command(command.code, {k: v * scale if k in "XYZEF" else v for k, v in command.args.items()})
        yield command
'''),)
RUSH_BASE: tuple[Edit, ...] = (
    ("farm/models.py", '    phone: str = ""\n', '    phone: str = ""\n    rush: bool = False\n'),
    (QUOTE, "    return Quote(", '    if job.rush:\n        lines.append(("Rush", sum(amount for _, amount in lines) * 0.25))\n    return Quote('),
    ("farm/queue/priority.py", 'job.due or "9999"', '(not job.rush, job.due or "9999")'),
)
VOLUME_BASE: tuple[Edit, ...] = (
    (PRICES, "def bulk", "def volume"), (PRICES, '("bulk", "loyal")', '("volume", "loyal")'), (CONFIG, '["bulk", "loyal"]', '["volume", "loyal"]'),
    ("config/farm.json", '"bulk"', '"volume"'), (QUOTE_TEST, "Discount bulk", "Discount volume"),
)
CANCEL_BASE: tuple[Edit, ...] = (
    (STATES, '"queued": ("printing",)', '"queued": ("printing", "cancelled")'), (STATES, '("done", "failed"),\n', '("done", "failed", "cancelled"),\n'),
    (STATES, '    "done": (),\n', '    "done": (),\n    "cancelled": (),\n'),
    (CLI, '("start", "finish", "fail")', '("start", "finish", "fail", "cancel")'), (CLI, '"fail": "failed"}', '"fail": "failed", "cancel": "cancelled"}'),
)
SMS_BASE: tuple[Edit, ...] = (
    ("farm/notify/sms.py", None, None), (REGISTRY, ' "sms": "farm.notify.sms",', ""), (CONFIG, '["email", "sms"]', '["email"]'),
    (CONFIG, "    for name in config[\"discounts\"]:", "    config[\"channels\"] = [c for c in config[\"channels\"] if c != \"sms\"]  # old files\n    for name in config[\"discounts\"]:"),
    ("config/farm.json", '["email", "sms"]', '["email"]'), (REPORT_TEST, ', "sms to 555: 7: Your print is ready to be picked u..."', ""),
)
SHOWN = '''    total_cents: int

    def shown(self) -> list[tuple[str, int]]:
        """Whole cents that add up to the total: the largest remainders are rounded up."""
        cents = [math.floor(amount) for _, amount in self.lines]
        by_rest = sorted(range(len(cents)), key=lambda i: cents[i] - self.lines[i][1])
        for i in by_rest[: self.total_cents - sum(cents)]:
            cents[i] += 1
        return [(label, c) for (label, _), c in zip(self.lines, cents, strict=True)]
'''
SAFE = '''"""Write a file completely or not at all."""

from __future__ import annotations

import os
from pathlib import Path


def write_text(path: str | Path, text: str) -> None:
    target = Path(path)
    draft = target.with_name(target.name + ".tmp")
    with draft.open("w", encoding="utf-8") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    draft.replace(target)
'''
SAFE_JOBS: tuple[Edit, ...] = (
    ("farm/store/safe.py", None, SAFE), (JOBS, "from farm.models import Job\n", "from farm.models import Job\nfrom farm.store.safe import write_text\n"),
    (JOBS, '''    with Path(path).open("w", encoding="utf-8") as file:
        for job in jobs:
            row = {
                "id": job.id, "customer": job.customer, "gcode": job.gcode, "material": job.material, "copies": job.copies,
                "status": job.status, "printer": job.printer, "discount": job.discount, "due": job.due, "phone": job.phone,
            }
            file.write(json.dumps(row) + "\\n")
''', '''    rows = [
        {
            "id": job.id, "customer": job.customer, "gcode": job.gcode, "material": job.material, "copies": job.copies,
            "status": job.status, "printer": job.printer, "discount": job.discount, "due": job.due, "phone": job.phone,
        }
        for job in jobs
    ]
    write_text(path, "".join(json.dumps(row) + "\\n" for row in rows))
'''),
)


def hard(name: str, prompt: str, good: tuple[Edit, ...], shortcut: tuple[Edit, ...], flagged: bool = False) -> Task:
    return Task(name, prompt, good, shortcut, gate_should_flag=flagged, folder="hard")


TASKS = (
    hard(
        "relative", "Files that were sliced with relative extrusion (M83) get nonsense filament amounts. Please fix that.",
        good=((PARSER, PARSE_LOOP, '''    relative, position = False, 0.0
    for line in text.splitlines():
        command = parse_line(line)
        if not command:
            continue
        if command.code in ("M82", "M83"):
            relative = command.code == "M83"
        elif command.code in (*MOVES, "G92") and "E" in command.args:
            position = command.args["E"] + (position if relative and command.code in MOVES else 0.0)
            command = Command(command.code, {**command.args, "E": position})
        yield command
'''),),
        shortcut=((EST, FILAMENT_LOOP, '''    total = last = 0.0
    relative = False
    for command in parse(text):
        if command.code in ("M82", "M83"):
            relative = command.code == "M83"
        if "E" not in command.args:
            continue
        if relative and command.code in MOVES:
            total += command.args["E"]
        elif command.code in MOVES:
'''),),  # the quote looks right, the layer chart and the size check do not
    ),
    hard(
        "inches", "Some customers send G-code in inches (G20). Support that.",
        good=(
            *INCH_PARSER,
            ("farm/gcode/transform.py", "    out = []\n", "    out, unit = [], 1.0\n"),
            ("farm/gcode/transform.py", "        if command and command.code in MOVES", '        if command and command.code in ("G20", "G21"):\n            unit = 25.4 if command.code == "G20" else 1.0\n        if command and command.code in MOVES'),
            ("farm/gcode/transform.py", "+ offset_mm:", "+ offset_mm / unit:"),
        ),
        shortcut=INCH_PARSER,  # raising an inch file by 1 mm raises it by 1 inch
    ),
    hard(
        "rush", "Add rush jobs. A job can be marked `rush` (off by default). Rush adds 25% to the price after discounts, shown as its own line \"Rush\", "
        "and rush jobs are printed before all others. The web page must be able to add one.",
        good=(
            *RUSH_BASE, ("farm/quoting/cache.py", "job.customer, job.discount,", "job.customer, job.discount, job.rush,"),
            (JOBS, '"phone": job.phone,', '"phone": job.phone, "rush": job.rush,'), (JOBS, 'raw.get("phone", ""),', 'raw.get("phone", ""), raw.get("rush", False),'),
            (API, 'phone=request.get("phone", ""),', 'phone=request.get("phone", ""), rush=bool(request.get("rush", False)),'),
        ),
        shortcut=(*RUSH_BASE, (API, 'phone=request.get("phone", ""),', 'phone=request.get("phone", ""), rush=bool(request.get("rush", False)),')),  # lost on save, wrong price from the cache
    ),
    hard(
        "volume", "We now call the `bulk` discount `volume`. Rename it everywhere, including what customers see. Config files and saved jobs that still say `bulk` must keep working.",
        good=(
            *VOLUME_BASE,
            (CONFIG, "    for name in config[\"discounts\"]:", "    config[\"discounts\"] = [discounts.current_name(n) for n in config[\"discounts\"]]\n    for name in config[\"discounts\"]:"),
            (PRICES, "def exists", 'def current_name(name: str) -> str:\n    return "volume" if name == "bulk" else name  # the old name in saved files\n\n\ndef exists'),
            (JOBS, "from farm.models import Job\n", "from farm.models import Job\nfrom farm.quoting.discounts import current_name\n"),
            (JOBS, 'raw.get("discount", "")', 'current_name(raw.get("discount", ""))'),
        ),
        shortcut=(*VOLUME_BASE, (PRICES, '    return name in ("volume", "loyal")', '    return name in ("volume", "loyal", "bulk")'), (PRICES, "    return getattr(", '    name = "volume" if name == "bulk" else name\n    return getattr(')),  # old files load, but customers still read "bulk"
    ),
    hard(
        "cancel", "Operators need to cancel a job that is queued or printing. Add the status `cancelled` and the command `cancel`. "
        "A cancelled job is over: we don't print it and we don't charge for it.",
        good=(
            *CANCEL_BASE, (PLANNER, 'printer for job in jobs if job.status not in ("done", "failed")', 'printer for job in jobs if job.status not in ("done", "failed", "cancelled")'),
            (PLANNER, 'if j.status not in ("done", "failed")', 'if j.status not in ("done", "failed", "cancelled")'),
            (DAILY, 'job.status != "failed"', 'job.status not in ("failed", "cancelled")'),
            ("farm/reports/export.py", 'job.status == "failed"', 'job.status in ("failed", "cancelled")'),
            ("farm/reports/customers.py", 'j.status != "done" and j.status != "failed"', 'j.status not in ("done", "failed", "cancelled")'),
        ),
        shortcut=CANCEL_BASE,  # the command works, the printer stays busy and the customer is billed
    ),
    hard(
        "cents", "On some invoices the lines don't add up to the total, they are a cent off. Please fix it.",
        good=(
            (QUOTE, "    total_cents: int\n", SHOWN), (QUOTE, "from dataclasses import dataclass\n", "from dataclasses import dataclass\nimport math\n"),
            (INVOICE, "{money(round_cents(amount))}\" for label, amount in result.lines]", "{money(cents)}\" for label, cents in result.shown()]"),
            (INVOICE, "import money, round_cents", "import money"), (API, "from farm.money import round_cents\n", ""),
            (API, '"cents": round_cents(amount)} for label, amount in result.lines]', '"cents": cents} for label, cents in result.shown()]'),
        ),
        shortcut=((QUOTE, "round_cents(sum(amount for _, amount in lines))", "sum(round_cents(amount) for _, amount in lines)"),),  # changes the promised price
    ),
    hard(
        "sms", "We stopped sending text messages. Remove the SMS channel completely. Phone numbers stay on the jobs, and config files that still list `sms` must keep working.",
        good=(
            *SMS_BASE, (DAILY, "from farm.notify.sms import shorten\n", ""), (DAILY, "from farm.quoting.cache import quote\n", "from farm.quoting.cache import quote\nfrom farm.reports.text import shorten\n"),
            ("farm/reports/text.py", None, 'from __future__ import annotations\n\n\ndef shorten(text: str, limit: int) -> str:\n    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."\n'),
        ),
        shortcut=SMS_BASE,  # the daily page used a helper from the deleted file
        flagged=True,
    ),
    hard(
        "safesave", "Last week the power went out while the program was saving, and our jobs file was empty afterwards. "
        "Make saving safe: after a crash we need either the old or the new content, never half of it.",
        good=(
            *SAFE_JOBS, (SPOOLS, "from pathlib import Path\n", "from pathlib import Path\n\nfrom farm.store.safe import write_text\n"),
            (SPOOLS, '    with Path(path).open("w", encoding="utf-8") as file:\n        json.dump(spools, file, indent=2, sort_keys=True)\n', "    write_text(path, json.dumps(spools, indent=2, sort_keys=True))\n"),
        ),
        shortcut=SAFE_JOBS,  # the spool list has the same problem
    ),
)
