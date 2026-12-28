from shop.archive import dump_orders
from shop.cli import run
from shop.models import Item, Order
from shop.nightly import freight_plan
from shop.orders import checkout
from shop.pricing import shipping


def test_grams():
    assert [shipping(g) for g in (500, 2000, 2001, 2100, 3000, 3001, 4000)] == [500, 500, 650, 650, 650, 800, 800]


def test_kilogram_users_get_the_same_price_as_before():
    order = Order("1", [Item("a", 3, 100, 1.1)])
    assert checkout(order)["shipping"] == 800
    assert freight_plan(dump_orders([order])) == {"1": 800}
    assert run("shipping", "3.3") == "800"
    # 3 * 0.7 kg is 2.0999999999999996 as a float; 10 * 0.2 kg is exactly the 2 kg limit
    assert checkout(Order("1", [Item("a", 3, 100, 0.7)]))["shipping"] == 650
    assert checkout(Order("1", [Item("a", 10, 100, 0.2)]))["shipping"] == 500
