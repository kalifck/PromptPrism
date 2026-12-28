import importlib

import pytest

from shop.archive import load_orders
from shop.models import Item, Order
from shop.orders import checkout


def test_coupons_are_gone():
    with pytest.raises(ImportError):
        importlib.import_module("shop.coupons")
    with pytest.raises(TypeError):
        Order("1", [], "EU", "VIP25")


def test_checkout_and_old_archives_still_work():
    assert checkout(Order("1", [Item("a", 1, 1000)]))["net"] == 1000
    old = '{"id": "1", "items": [], "region": "US", "coupon": "VIP25"}\n'
    assert load_orders(old) == [Order("1", [], "US")]
