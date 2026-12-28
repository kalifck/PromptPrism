import shop.pricing
from shop.archive import dump_orders
from shop.cli import run
from shop.models import Item, Order
from shop.nightly import freight_plan
from shop.orders import checkout
from shop.report import summary

ORDER = Order("1", [Item("a", 2, 150, 1.5)])


def test_new_name_only():
    assert shop.pricing.items_total(ORDER.items) == 300
    assert not hasattr(shop.pricing, "net_total")


def test_every_user_still_works(tmp_path):
    assert checkout(ORDER)["net"] == 300
    assert summary([ORDER]) == "1: 3.00 (EU)\nrevenue 3.00"
    assert freight_plan(dump_orders([ORDER])) == {"1": 650}
    path = tmp_path / "items.csv"
    path.write_text("sku,quantity,price_cents,weight_kg\na,2,150,0.5\n")
    assert run("net", str(path)) == "300"
