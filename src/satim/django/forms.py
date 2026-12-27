from typing import Any

from django import forms

from satim._texts import TEXTS
from satim.django import conf
from satim.django.models import Payment, stuck_remainder_message
from satim.money import from_centimes


class CheckoutForm(forms.Form):
    """What SATIM wants next to the pay button: the terms, accepted by the customer.

    SATIM also wants a captcha. Choose one and add its field in a subclass.
    """

    accept_terms = forms.BooleanField()

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["accept_terms"].label = TEXTS[conf.current_language()].terms


class ReceiptEmailForm(forms.Form):
    email = forms.EmailField()


class RefundForm(forms.Form):
    amount = forms.DecimalField(max_digits=12, decimal_places=2, min_value=from_centimes(50_00))
    left = forms.DecimalField(widget=forms.HiddenInput)
    """What could be refunded when the page was opened: a double click must not refund twice."""

    def __init__(self, *args: Any, payment: Payment, **kwargs: Any) -> None:
        left = payment.amount_left
        kwargs.setdefault("initial", {"amount": left, "left": left})
        super().__init__(*args, **kwargs)
        self.payment = payment
        self.fields["amount"].help_text = f"In dinars, {payment.amount_left} at most."

    def clean_left(self) -> Any:
        if self.cleaned_data["left"] != self.payment.amount_left:
            raise forms.ValidationError("This payment was refunded in the meantime. Look again.")
        return self.cleaned_data["left"]

    def clean_amount(self) -> Any:
        amount = self.cleaned_data["amount"]
        if amount > self.payment.amount_left:
            raise forms.ValidationError(f"Only {self.payment.amount_left} DZD can be refunded.")
        if message := stuck_remainder_message(self.payment.amount_left, amount):
            raise forms.ValidationError(message)
        return amount
