"""Authoritative Decimal-only pricing and tax policy calculations.

Pricing policy (INR):
- ``subtotal_amount``: sum of ``unit_price * quantity`` using DB prices.
- ``delivery_fee``: configured flat fee (default INR 40.00).
- ``tax_amount``: configured GST rate (default 5%) applied to subtotal,
  rounded half-up to 2 decimal places.
- ``total_amount``: ``subtotal_amount + delivery_fee + tax_amount``.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.core.config import get_settings

TWO_PLACES = Decimal("0.01")


def quantize_money(amount: Decimal) -> Decimal:
    """Round a ``Decimal`` monetary value to 2 places using ``ROUND_HALF_UP``."""
    return amount.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class PriceBreakdown:
    """Exact monetary breakdown for a cart or order."""

    subtotal_amount: Decimal
    delivery_fee: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    requires_high_value_confirm: bool


def calculate_price_breakdown(
    *,
    subtotal: Decimal,
    delivery_fee: Decimal | None = None,
    tax_rate: Decimal | None = None,
    high_value_threshold: Decimal | None = None,
) -> PriceBreakdown:
    """Compute exact subtotal, delivery fee, GST tax, and final total."""
    settings = get_settings()
    sub = quantize_money(Decimal(subtotal))
    fee = quantize_money(
        settings.default_delivery_fee_inr if delivery_fee is None else Decimal(delivery_fee)
    )
    rate = settings.gst_tax_rate if tax_rate is None else Decimal(tax_rate)
    threshold = (
        settings.high_value_order_threshold_inr
        if high_value_threshold is None
        else Decimal(high_value_threshold)
    )
    tax = quantize_money(sub * rate) if sub > Decimal("0.00") else Decimal("0.00")
    total = quantize_money(sub + fee + tax) if sub > Decimal("0.00") else Decimal("0.00")

    return PriceBreakdown(
        subtotal_amount=sub,
        delivery_fee=fee,
        tax_amount=tax,
        total_amount=total,
        requires_high_value_confirm=total > threshold,
    )
