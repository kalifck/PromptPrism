import pytest

from farm.gcode.bounds import printed_box
from farm.gcode.estimate import filament_mm, print_seconds
from farm.gcode.layers import layer_usage
from farm.gcode.transform import raise_z

MM = "G21\nG92 E0\nG1 Z2.54 F2540\nG1 X25.4 Y50.8 E25.4\nG1 E12.7\nG92 E0\nG1 Z5.08\nG1 X50.8 E2.54\n"
INCH = "G20\nG92 E0\nG1 Z0.1 F100\nG1 X1 Y2 E1\nG1 E0.5\nG92 E0\nG1 Z0.2\nG1 X2 E0.1\n"


def flat(value):
    return [x for part in value for x in part] if isinstance(value, (list, tuple)) else value


@pytest.mark.parametrize("measure", [filament_mm, print_seconds, layer_usage, printed_box])
def test_same_part_same_answer(measure):
    assert flat(measure(INCH)) == pytest.approx(flat(measure(MM)), abs=0.002)


def test_units_can_change_halfway():
    assert filament_mm("G20\nG1 X1 E1\nG21\nG1 X30 E30.4\n") == pytest.approx(30.4)


def test_raising_is_still_in_millimetres():
    box = printed_box(raise_z(INCH, 2.54))
    assert box is not None
    low, high = box
    assert (low[2], high[2]) == pytest.approx((5.08, 7.62), abs=0.01)
    assert raise_z("G1 Z0.2\n", 0.1) == "G1 Z0.3\n"
