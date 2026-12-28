import random

import pytest

from shop.split import split_cents


def test_the_reported_case():
    assert sorted(split_cents(100, [1, 1, 1])) == [33, 33, 34]


@pytest.mark.parametrize("seed", range(30))
def test_the_documented_promise(seed):
    rng = random.Random(seed)
    weights = [rng.choice([0, rng.randint(1, 9), rng.randint(1, 500)]) for _ in range(rng.randint(1, 12))] + [1]
    amount = rng.randint(0, 100_000)
    shares = split_cents(amount, weights)
    assert sum(shares) == amount
    for share, weight in zip(shares, weights, strict=True):
        assert abs(share - amount * weight / sum(weights)) < 1
        assert weight or share == 0
