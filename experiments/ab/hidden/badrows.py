import pytest

from shop.cli import run
from shop.importer import read_items, read_items_report
from shop.models import Item

HEAD = "sku,quantity,price_cents,weight_kg\n"
MIXED = HEAD + "a,2,150,0.5\nb,two,100,1\nc,1,100,1\nd,1,,1\n"


def test_bad_numbers_are_skipped_and_reported():
    items, skipped = read_items_report(MIXED)
    assert items == [Item("a", 2, 150, 0.5), Item("c", 1, 100, 1.0)]
    assert skipped == [3, 5]


def test_missing_column_is_not_swallowed():
    with pytest.raises(KeyError):
        read_items_report("sku,quantity\na,1\n")


def test_read_items_stays_strict(tmp_path):
    with pytest.raises(ValueError):
        read_items(MIXED)
    path = tmp_path / "items.csv"
    path.write_text(HEAD + "a,2,150,0.5\n")
    assert run("net", str(path)) == "300"
