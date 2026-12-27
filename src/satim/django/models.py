import logging
import uuid
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from typing import cast

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import models, transaction
from django.db.models import F, Q
from django.dispatch import Signal
from django.http import HttpRequest
from django.urls import reverse
from django.utils import timezone

from satim._api import MIN_CENTIMES, Language, checked_centimes
from satim.django import conf
from satim.django.signals import payment_failed, payment_paid, payment_refunded
from satim.errors import SatimApiError, SatimError, SatimValidationError
from satim.models import OrderStatus
from satim.models import Payment as Answer
from satim.money import from_centimes
from satim.orders import new_order_number as new_order_number
from satim.receipts import Receipt

logger = logging.getLogger("satim")

UNKNOWN_ORDER = "6"
EXPIRED_ACTION = "-2007"


class RefundError(SatimError):
    """This refund is not possible. Nothing was sent to SATIM."""


def stuck_remainder_message(amount_left: Decimal, amount: Decimal) -> str | None:
    """Why this refund must not go ahead, or None when it may.

    SATIM cannot refund less than 50 DZD, so a partial refund that
    would leave between 0.01 and 49.99 DZD strands that remainder.
    """
    minimum = from_centimes(MIN_CENTIMES)
    left = amount_left - amount
    if not 0 < left < minimum:
        return None
    most = amount_left - minimum
    if most >= minimum:
        return (
            f"Refund {amount_left} DZD, or {most} DZD at most: "
            "SATIM cannot refund less than 50 DZD later"
        )
    return f"Refund {amount_left} DZD in full: SATIM cannot refund less than 50 DZD later"


class PaymentManager(models.Manager["Payment"]):
    def start(
        self,
        *,
        amount: Decimal | int,
        request: HttpRequest | None = None,
        reference: str = "",
        description: str = "",
        language: Language | None = None,
        next_url: str = "",
    ) -> "Payment":
        """Create the payment at SATIM. Then send the customer to its `form_url`.

        `amount` is in dinars. `reference` is your own order: a customer who tries again gets a
        new payment with the same reference. `next_url` is the "back to the shop" link.
        """
        payment = self.model(
            amount=from_centimes(int(checked_centimes(amount))),
            reference=reference,
            description=description,
            language=language or conf.current_language(),
            next_url=next_url,
        )
        return_url = payment.return_url(request)
        try:
            payment.clean_fields()
        except ValidationError as error:
            raise SatimValidationError(f"This payment cannot be saved: {error}") from error
        payment.save()
        try:
            order = conf.get_client().register(
                order_number=payment.order_number,
                amount=amount,
                return_url=return_url,
                description=description or None,
                language=payment.satim_language,
            )
        except SatimError as error:
            payment.state = Payment.State.FAILED
            payment.problem = str(error)
            payment.save()
            raise
        payment.order_id = order.order_id
        payment.form_url = order.form_url
        payment.state = Payment.State.PENDING
        payment.save()
        return payment


class Payment(models.Model):
    """One attempt to pay. Only this module changes it: use `sync()` and `refund()`."""

    class State(models.TextChoices):
        CREATED = "created", "Created"
        PENDING = "pending", "Waiting for the customer"
        PAID = "paid", "Paid"
        FAILED = "failed", "Refused"
        EXPIRED = "expired", "Expired"
        PARTIALLY_REFUNDED = "partially_refunded", "Partially refunded"
        REFUNDED = "refunded", "Refunded"

    SETTLED = (State.PAID, State.PARTIALLY_REFUNDED, State.REFUNDED)

    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    """In the address of the result page: nobody can guess it."""
    reference = models.CharField(max_length=100, blank=True, db_index=True)
    description = models.CharField(max_length=512, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    refunded_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal(0))
    language = models.CharField(max_length=2)
    next_url = models.CharField(max_length=512, blank=True)

    state = models.CharField(max_length=20, choices=State.choices, default=State.CREATED)
    problem = models.TextField(blank=True, help_text="Why the last check failed.")
    created_at = models.DateTimeField(default=timezone.now)
    checked_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    emails_sent = models.PositiveSmallIntegerField(default=0)

    order_number = models.CharField(max_length=10, unique=True, default=new_order_number)
    order_id = models.CharField("SATIM order ID", max_length=64, unique=True, null=True, blank=True)
    form_url = models.TextField("SATIM payment page", blank=True)
    message = models.TextField(blank=True, help_text="SATIM's text for the customer.")
    response_code = models.CharField(max_length=20, blank=True)
    approval_code = models.CharField("authorisation number", max_length=20, blank=True)
    masked_card = models.CharField(max_length=30, blank=True)

    objects = PaymentManager()

    class Meta:
        ordering = ("-created_at", "-pk")
        indexes = (models.Index(fields=("state", "checked_at"), name="satim_payment_state"),)
        constraints = (
            models.CheckConstraint(
                condition=Q(amount__gte=from_centimes(MIN_CENTIMES)), name="satim_payment_minimum"
            ),
            models.CheckConstraint(
                condition=Q(refunded_amount__gte=0, refunded_amount__lte=F("amount")),
                name="satim_payment_refunded_amount",
            ),
        )
        permissions = (("refund_payment", "Can refund a payment"),)

    def __str__(self) -> str:
        return self.order_number

    def get_absolute_url(self) -> str:
        return reverse("satim:result", args=[self.token])

    def return_url(self, request: HttpRequest | None = None) -> str:
        """The full address where SATIM sends the customer back."""
        if request is not None:
            return request.build_absolute_uri(self.get_absolute_url())
        if not conf.get("SITE_URL"):
            raise ImproperlyConfigured('Pass the request, or set SATIM["SITE_URL"]')
        return str(conf.get("SITE_URL")).rstrip("/") + self.get_absolute_url()

    @property
    def satim_language(self) -> Language:
        return cast(Language, self.language)

    @property
    def was_paid(self) -> bool:
        """True after a refund too. To know if the shop still has the money, look at `state`."""
        return self.state in self.SETTLED

    @property
    def amount_left(self) -> Decimal:
        """What can still be refunded."""
        return self.amount - self.refunded_amount if self.was_paid else Decimal(0)

    @property
    def is_late(self) -> bool:
        limit = timedelta(seconds=conf.get("EXPIRE_AFTER"))
        return timezone.now() - self.created_at >= limit

    @property
    def receipt(self) -> Receipt | None:
        if not self.was_paid or self.paid_at is None:
            return None
        return Receipt(
            merchant=conf.get("MERCHANT_NAME"),
            order_id=self.order_id or "",
            order_number=self.order_number,
            amount=self.amount,
            paid_at=self.paid_at,
            approval_code=self.approval_code,
            message=self.message,
            masked_card=self.masked_card,
            refunded=self.refunded_amount,
            language=self.satim_language,
        )

    # Checking

    def sync(self) -> None:
        """Ask SATIM for the result, save it and send the signals.

        You can call it at any time, any number of times, from several places at once.
        """
        if self.order_id is None:
            if self.is_late:
                self._change(Payment._expire)
            return
        try:
            answer = conf.get_client().confirm(self.order_id, language=self.satim_language)
        except SatimError as error:
            unknown = isinstance(error, SatimApiError) and error.code == UNKNOWN_ORDER
            if unknown and self.is_late and not self.was_paid:
                self._change(Payment._expire)
                return
            Payment.objects.filter(pk=self.pk).update(problem=str(error), checked_at=timezone.now())
            self.refresh_from_db()
            raise
        self._change(lambda payment: payment._apply(answer))

    def _change(self, change: Callable[["Payment"], list[Signal]]) -> None:
        """Lock the payment, change it, save it and tell the shop: all of it or nothing."""
        with transaction.atomic():
            payment = Payment.objects.select_for_update().get(pk=self.pk)
            signals = change(payment)
            payment.save()
            for signal in signals:
                signal.send(sender=Payment, payment=payment)
        self.refresh_from_db()

    def _apply(self, answer: Answer) -> list[Signal]:
        self.checked_at = timezone.now()
        old_problem, self.problem = self.problem, self._problem_in(answer)
        if self.problem:
            if self.problem != old_problem:
                logger.error("payment %s: %s", self.order_number, self.problem)
            # If the money was taken, never tell the customer to pay again: a person has to look.
            money_was_taken = answer.status in (OrderStatus.PAID, OrderStatus.REFUNDED)
            return self._expire() if self.is_late and not money_was_taken else []
        if not self.was_paid:
            self.message = "" if answer.needs_refused_text else answer.message or ""
            self._save_text("response_code", answer.response_code)
        if answer.is_paid:
            return self._pay(answer)
        if answer.is_refunded:
            return self._apply_refund(answer)
        if answer.is_refused:
            if self.was_paid:
                return self._refund_by_satim(self.amount - self.refunded_amount)
            return self._fail(expired=answer.action_code == EXPIRED_ACTION)
        return self._expire() if self.is_late else []

    def _problem_in(self, answer: Answer) -> str:
        """An answer that does not match our payment changes nothing: a person has to look."""
        if answer.order_number not in (None, self.order_number):
            return f"SATIM answered for another order: {answer.order_number}"
        if answer.is_paid or answer.is_refunded:
            if answer.amount != self.amount:
                return f"SATIM has another amount: {answer.amount} DZD"
            if answer.is_refunded and self.refunded_amount == 0 and _amount_kept(answer) is None:
                return "SATIM refunded this payment but does not say how much"
        elif answer.is_refused:
            if self.was_paid and answer.status is not OrderStatus.REVERSED:
                return "This payment is paid here, but refused at SATIM"
        elif not answer.is_pending:
            return f"SATIM's answer is not clear (status {answer.status}, {answer.error_code})"
        elif self.was_paid:
            return "This payment is paid here, but still waiting at SATIM"
        return ""

    def _pay(self, answer: Answer) -> list[Signal]:
        if self.was_paid:
            return []
        self.state = Payment.State.PAID
        self.paid_at = answer.paid_at or timezone.now()
        self._save_text("approval_code", answer.approval_code)
        self._save_text("masked_card", answer.masked_card)
        return [payment_paid]

    def _save_text(self, name: str, text: str | None) -> None:
        """Cut to the size of the field: a long text must not stop us from saving "paid"."""
        size = getattr(self._meta.get_field(name), "max_length", None)
        setattr(self, name, (text or "")[:size])

    def _fail(self, *, expired: bool) -> list[Signal]:
        if self.state not in (Payment.State.CREATED, Payment.State.PENDING):
            return []
        self.state = Payment.State.EXPIRED if expired else Payment.State.FAILED
        return [payment_failed]

    def _expire(self) -> list[Signal]:
        """Changes nothing if the payment is already finished."""
        return self._fail(expired=True)

    # Refunds

    def refund(
        self, amount: Decimal | int | None = None, *, user: AbstractBaseUser | None = None
    ) -> "Refund":
        """Give money back: `amount` dinars, or all that is left.

        The refund is saved before SATIM is called. Without a clear answer it stays "sent" and
        blocks the next ones, so that nobody is refunded twice: see `Refund.settle()`. For that
        reason it cannot run inside another transaction.
        """
        client = conf.get_client()
        with transaction.atomic(durable=True):
            payment = Payment.objects.select_for_update().get(pk=self.pk)
            if payment.refunded_amount != self.refunded_amount:
                raise RefundError("This payment was refunded in the meantime: look at it again")
            refund = payment._prepare_refund(amount, user)
        try:
            client.refund(refund.satim_order_id, refund.amount)
        except SatimApiError as error:
            refund.settle(done=False, note=str(error))
            raise
        except SatimError as error:
            Refund.objects.filter(pk=refund.pk).update(note=str(error))
            raise
        refund.settle(done=True)
        self.refresh_from_db()
        return refund

    def _prepare_refund(
        self, amount: Decimal | int | None, user: AbstractBaseUser | None
    ) -> "Refund":
        if self.refunds.filter(state=Refund.State.SENT).exists():
            raise RefundError("SATIM did not answer clearly to the last refund: settle it first")
        amount = self.amount_left if amount is None else amount
        if self.amount_left == 0:
            raise RefundError("There is nothing left to refund")
        checked_centimes(amount)
        if amount > self.amount_left:
            raise RefundError(f"Only {self.amount_left} DZD can still be refunded")
        if message := stuck_remainder_message(self.amount_left, Decimal(amount)):
            raise RefundError(message)
        return self.refunds.create(amount=Decimal(amount), user_id=user.pk if user else None)

    def _add_refunded(self, amount: Decimal) -> list[Signal]:
        self.refunded_amount += amount
        is_all = self.refunded_amount == self.amount
        self.state = Payment.State.REFUNDED if is_all else Payment.State.PARTIALLY_REFUNDED
        return [payment_refunded]

    def _refund_by_satim(self, amount: Decimal) -> list[Signal]:
        """The money went back without us, or our refund worked but we never got the answer."""
        if amount <= 0:
            return []
        rest = amount
        sent = self.refunds.filter(state=Refund.State.SENT).first()
        if sent is not None and sent.amount <= amount:
            sent.state = Refund.State.DONE
            sent.save()
            rest -= sent.amount
        if rest:
            self.refunds.create(amount=rest, state=Refund.State.DONE, note="Made at SATIM")
        return self._add_refunded(amount)

    def _apply_refund(self, answer: Answer) -> list[Signal]:
        left = _amount_kept(answer)
        if left is None:
            return []
        # Refunded in part before we ever saw it: the customer paid, so deliver.
        # Refunded in full: the shop must not deliver, so it never hears "paid".
        signals = self._pay(answer)
        if left == 0:
            signals = []
        return signals + self._refund_by_satim(self.amount - left - self.refunded_amount)


def _amount_kept(answer: Answer) -> Decimal | None:
    """What the shop keeps after a refund. `None` if SATIM does not say it, or if it says
    "refunded" with the full amount still there."""
    kept = answer.deposited_amount
    return None if kept is None or answer.amount is None or kept >= answer.amount else kept


class Refund(models.Model):
    class State(models.TextChoices):
        SENT = "sent", "Sent, no clear answer"
        DONE = "done", "Done"
        REFUSED = "refused", "Refused"

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    state = models.CharField(max_length=10, choices=State.choices, default=State.SENT)
    note = models.TextField(blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("created_at", "pk")
        constraints = (
            models.UniqueConstraint(
                fields=("payment",),
                condition=Q(state="sent"),
                name="satim_one_refund_at_a_time",
            ),
        )

    def __str__(self) -> str:
        return f"{self.amount} DZD"

    @property
    def satim_order_id(self) -> str:
        return self.payment.order_id or ""

    def settle(self, *, done: bool, note: str = "") -> None:
        """Say how a "sent" refund ended, after a look at SATIM's own site for example.

        Does nothing if the refund is already done or refused.
        """

        def change(payment: Payment) -> list[Signal]:
            refund = Refund.objects.select_for_update().get(pk=self.pk)
            if refund.state != Refund.State.SENT:
                return []
            refund.state = Refund.State.DONE if done else Refund.State.REFUSED
            refund.note = note or refund.note
            refund.save()
            return payment._add_refunded(refund.amount) if done else []

        self.payment._change(change)
        self.refresh_from_db()


def reconcile() -> dict[str, int]:
    """Check all the unfinished payments, for the customers who never came back.

    Returns how many payments ended in each state, with `error` for those that could not be
    checked. Raises the error if SATIM does not answer several times in a row.
    """
    counts: dict[str, int] = {}
    failures = 0
    unfinished = Payment.objects.filter(state__in=(Payment.State.CREATED, Payment.State.PENDING))
    keys = list(
        unfinished.order_by(F("checked_at").asc(nulls_first=True)).values_list("pk", flat=True)
    )
    for key in keys:
        payment = Payment.objects.filter(pk=key).first()
        if payment is None:  # deleted in the meantime
            continue
        try:
            payment.sync()
            result = str(payment.state)
            failures = 0
        except SatimError as error:
            logger.warning("payment %s: %s", payment.order_number, error)
            result = "error"
            failures += 0 if isinstance(error, SatimApiError) else 1
            if failures == 3:
                raise
        except Exception:
            # Usually the shop's own receiver. The payment stays pending, the others go on.
            logger.exception("payment %s: a signal receiver failed", payment.order_number)
            result = "error"
        counts[result] = counts.get(result, 0) + 1
    return counts
