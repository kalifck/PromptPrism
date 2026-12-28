"""Turn an order into the amounts the customer pays."""

from __future__ import annotations

from shop.coupons import coupon_discount
from shop.models import Order
from shop.pricing import net_total, shipping, tax


def checkout(order: Order) -> dict[str, int]:
    net = net_total(order.items)
    net -= coupon_discount(net, order.coupon)
    freight = shipping(sum(i.quantity * i.weight_kg for i in order.items))
    vat = tax(net, order.region)
    return {"net": net, "tax": vat, "shipping": freight, "total": net + vat + freight}
