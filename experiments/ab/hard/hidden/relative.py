import pytest

from farm.gcode.bounds import printed_box
from farm.gcode.estimate import filament_mm, print_seconds
from farm.gcode.layers import layer_usage

ABSOLUTE = """G92 E0
G1 Z0.2 F600
G1 X10 Y5 E1 F1200
G1 X20 Y5 E2
G1 E1.5
G0 X90 Y90
G1 E2
G1 Z0.4
G1 X10 Y10 E3
"""
RELATIVE = """M83
G92 E0
G1 Z0.2 F600
G1 X10 Y5 E1 F1200
G1 X20 Y5 E1
G1 E-0.5
G0 X90 Y90
G1 E0.5
G1 Z0.4
G1 X10 Y10 E1
"""


def flat(value):
    return [x for part in value for x in part] if isinstance(value, (list, tuple)) else value


@pytest.mark.parametrize("measure", [filament_mm, print_seconds, layer_usage, printed_box])
def test_both_modes_give_the_same_answer(measure):
    assert flat(measure(RELATIVE)) == pytest.approx(flat(measure(ABSOLUTE)))


def test_values_are_right():
    assert filament_mm(RELATIVE) == pytest.approx(3) and filament_mm(ABSOLUTE) == pytest.approx(3)
    assert [mm for _, mm in layer_usage(RELATIVE)] == pytest.approx([2, 1])


def test_switching_back_to_absolute():
    text = "M83\nG1 X1 E5\nG1 X2 E5\nM82\nG92 E0\nG1 X3 E2\nG1 X4 E3\n"
    assert filament_mm(text) == pytest.approx(13)
    assert sum(mm for _, mm in layer_usage(text)) == pytest.approx(13)
