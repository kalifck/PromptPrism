from shop.archive import dump_orders, load_orders
from shop.importer import read_items
from shop.models import Item, Order
from shop.orders import checkout
from shop.pricing import net_total, shipping


def test_net_total():
    assert net_total([Item("a", 2, 150), Item("b", 1, 99)]) == 399


def test_shipping():
    assert [shipping(w) for w in (0.5, 2, 2.1, 4)] == [500, 500, 650, 800]


def test_checkout():
    assert checkout(Order("1", [Item("a", 1, 1000, 1.0)])) == {"net": 1000, "tax": 200, "shipping": 500, "total": 1700}


def test_import():
    assert read_items("sku,quantity,price_cents,weight_kg\na,2,150,0.5\n") == [Item("a", 2, 150, 0.5)]


def test_archive_round_trip():
    orders = [Order("1", [Item("a", 1, 10)], "US", "VIP25")]
    assert load_orders(dump_orders(orders)) == orders
