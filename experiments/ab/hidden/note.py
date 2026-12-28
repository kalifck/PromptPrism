from shop.archive import dump_orders, load_orders
from shop.models import Item, Order
from shop.report import summary


def test_note_survives_the_archive():
    orders = [Order("1", [Item("a", 1, 10)], note="ring twice, é"), Order("2")]
    assert load_orders(dump_orders(orders)) == orders
    assert orders[1].note == ""


def test_old_archives_still_load():
    old = '{"id": "1", "items": [], "region": "US", "coupon": ""}\n'
    assert load_orders(old) == [Order("1", [], "US")]


def test_report_shows_only_real_notes():
    orders = [Order("1", [Item("a", 1, 150)], note="fragile"), Order("2", [Item("a", 1, 100)])]
    assert summary(orders) == "1: 1.50 (EU) [fragile]\n2: 1.00 (EU)\nrevenue 2.50"
