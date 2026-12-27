"""What SATIM answers, as typed objects."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import IntEnum
from typing import Any


class OrderStatus(IntEnum):
    """Where an order is. Only `PAID` means that the merchant has the money."""

    UNKNOWN_DECLINE = -1
    REGISTERED = 0
    """Created, not paid yet."""
    APPROVED = 1
    """Money on hold, not taken yet."""
    PAID = 2
    REVERSED = 3
    """Authorisation cancelled. Some public sources use it for a refused payment."""
    REFUNDED = 4
    """Refunded, fully or in part."""
    AUTHENTICATING = 5
    """The bank is checking the customer. In the platform's documentation, not in SATIM's list."""
    DECLINED = 6


_PENDING = {OrderStatus.REGISTERED, OrderStatus.APPROVED, OrderStatus.AUTHENTICATING}
REFUSED = {OrderStatus.UNKNOWN_DECLINE, OrderStatus.REVERSED, OrderStatus.DECLINED}


@dataclass(frozen=True, slots=True, kw_only=True)
class RegisteredOrder:
    """A new order. Save `order_id`, then send the customer to `form_url`."""

    order_id: str
    form_url: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Payment:
    """What SATIM says about an order.

    At most one of `is_paid`, `is_pending`, `is_refused` and `is_refunded` is true. If none is,
    the answer is unclear: keep the payment as it was and ask again later.
    """

    order_id: str
    order_number: str | None
    status: OrderStatus | None
    """`None` when SATIM sent no status, or one we do not know: look in `raw`."""
    amount: Decimal | None
    """Amount of the order, in dinars. Compare it with your own order before you deliver."""
    deposited_amount: Decimal | None
    """Amount taken from the card, in dinars. SATIM does not always send it."""
    currency: str | None
    error_code: str
    error_message: str | None
    action_code: str | None
    response_code: str | None
    message: str | None
    """SATIM's text for the customer. The return page has to show it."""
    approval_code: str | None
    masked_card: str | None
    paid_at: datetime | None
    """Only `status()` gives it."""
    raw: Mapping[str, Any] = field(repr=False)
    """The full answer. It holds the customer's name and card expiry date: do not log it."""

    @property
    def is_paid(self) -> bool:
        """The money was taken. False again after a refund, even a partial one."""
        return self.status is OrderStatus.PAID and self.error_code == "0"

    @property
    def is_pending(self) -> bool:
        """The customer has not finished yet: ask again later."""
        return self.status in _PENDING and self.error_code == "0"

    @property
    def is_refused(self) -> bool:
        """Refused, cancelled or expired: this order will never be paid."""
        if self.status in REFUSED:
            return True
        # Code 2 is a refused card. With a "paid" status the answer contradicts itself.
        return self.error_code == "2" and self.status in (None, *_PENDING)

    @property
    def needs_refused_text(self) -> bool:
        """SATIM's text may say "accepted" here, but the list requires our own refusal sentence."""
        return (
            self.status is OrderStatus.REVERSED
            and self.response_code == "00"
            and self.error_code == "0"
        )

    @property
    def is_refunded(self) -> bool:
        """Some or all of the money went back to the customer."""
        return self.status is OrderStatus.REFUNDED
