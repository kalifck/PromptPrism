from shop.coupons import coupon_discount
from shop.models import Item, Order
from shop.orders import checkout


def test_known_and_unknown_codes():
    assert coupon_discount(1000, "VIP25") == 250
    assert coupon_discount(1000, "nope") == 0


def test_checkout_with_coupon():
    assert checkout(Order("1", [Item("a", 1, 1000)], coupon="WELCOME10"))["net"] == 900
