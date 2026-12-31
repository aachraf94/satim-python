from decimal import Decimal
from typing import Any

from django import forms, template

from satim._texts import TEXTS
from satim.django import conf
from satim.receipts import format_amount

register = template.Library()


@register.inclusion_tag("satim/checkout.html")
def satim_checkout(
    form: forms.Form, amount: Decimal | int, terms_url: str = "", payment_terms_url: str = ""
) -> dict[str, Any]:
    """The amount, the terms, your captcha and the pay button, as SATIM wants them."""
    language = conf.current_language()
    return {
        "form": form,
        "amount": format_amount(Decimal(amount), language),
        "terms_url": terms_url,
        "payment_terms_url": payment_terms_url,
        "texts": TEXTS[language],
        "direction": "rtl" if language == "ar" else "ltr",
    }
