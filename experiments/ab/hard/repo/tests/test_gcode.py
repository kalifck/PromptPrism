import pytest

from farm.gcode.bounds import fits, printed_box
from farm.gcode.estimate import filament_mm, print_seconds
from farm.gcode.layers import layer_usage
from farm.gcode.parser import parse
from farm.gcode.transform import raise_z
from farm.models import Printer

SQUARE = """G21 ; millimetres
G92 E0
G1 Z0.2 F600
G1 X10 Y0 E1 F1200
G1 X10 Y10 E2
G92 E0
G1 Z0.4
G1 X0 Y10 E1.5
G0 X200 Y200
"""


def test_parser_skips_comments_numbers_and_checksums():
    commands = list(parse("N10 G1 X1.5 (fast) Y-2 *71\n; only a comment\n\ng28\n"))
    assert [(c.code, c.args) for c in commands] == [("G1", {"X": 1.5, "Y": -2.0}), ("G28", {})]


def test_filament_and_time():
    assert filament_mm(SQUARE) == pytest.approx(3.5)
    assert print_seconds("G1 X10 F600\nG1 E-2 F1200\n") == pytest.approx(1.1)


def test_layers_and_size():
    assert layer_usage(SQUARE) == [(0.2, 2.0), (0.4, 1.5)]
    assert printed_box(SQUARE) == ((0.0, 0.0, 0.2), (10.0, 10.0, 0.4))
    assert fits(SQUARE, Printer("a")) and not fits(SQUARE, Printer("b", (5, 5, 5)))


def test_raise_z_leaves_the_rest_alone():
    assert raise_z("G1 Z0.2 F600 ; Z1\nM104 S200\n", 0.1) == "G1 Z0.3 F600 ; Z1\nM104 S200\n"
