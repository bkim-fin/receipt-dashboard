from __future__ import annotations


def calculate_tax(amount: float | None, rate: float) -> tuple[float | None, float | None]:
    if amount is None:
        return None, None
    total = round(amount * (1 + rate), 2)
    tax = round(total - amount, 2)
    return total, tax
