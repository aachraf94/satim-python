"""Build SATIM's requests and read its answers.

There is no network code here, so the sync and async clients share all of it.
"""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Generic, Literal, TypeVar, get_args
from urllib.parse import urlsplit

from satim.errors import SatimApiError, SatimResponseError, SatimValidationError
from satim.models import REFUSED, OrderStatus, Payment, RegisteredOrder
from satim.money import from_centimes, to_centimes

CERTIFICATION_URL = "https://test2.satim.dz/payment/rest"
"""For merchants preparing their certification."""
STAGING_URL = "https://test.satim.dz/payment/rest"
"""For merchants who are already certified."""
PRODUCTION_URL = "https://cib.satim.dz/payment/rest"
"""Real money. Some public sources use `https://satim.dz/payment/rest`: check your own guide."""

DZD = "012"
MIN_CENTIMES = 50_00
ACCESS_DENIED = "5"
SHORT_STATUS = "/getOrderStatus.do"

Language = Literal["ar", "fr", "en"]
T = TypeVar("T")


@dataclass(frozen=True, slots=True, kw_only=True)
class Endpoints:
    """Path of each call. Public sources disagree on two of them, so you can change them."""

    register: str = "/register.do"
    confirm: str = "/public/acknowledgeTransaction.do"
    """Or `/confirmOrder.do`."""
    status: str = "/getOrderStatusExtended.do"
    """Or `/getOrderStatus.do`."""
    refund: str = "/refund.do"


@dataclass(frozen=True, slots=True)
class Call(Generic[T]):
    """One request, and the function that reads its answer."""

    operation: str
    url: str
    data: dict[str, str] = field(repr=False)  # it holds the password
    parse: Callable[["Fields"], T]

    def read(self, status_code: int, body: bytes) -> T:
        if status_code != 200:
            raise SatimResponseError(f"{self.operation}: SATIM answered HTTP {status_code}")
        try:
            answer = json.loads(body)
        except ValueError:
            # `from None`: the original error would carry the whole answer into the logs.
            raise SatimResponseError(f"{self.operation}: SATIM did not answer in JSON") from None
        if not isinstance(answer, dict):
            raise SatimResponseError(f"{self.operation}: SATIM did not answer with an object")
        return self.parse(Fields(answer))


class Fields:
    """Reads an answer whatever the case of the names (`errorCode`, `ErrorCode`)
    and the type of the values (`0`, `"0"`)."""

    def __init__(self, raw: Mapping[str, Any]) -> None:
        self.raw = raw
        self._values = {name.lower(): value for name, value in raw.items()}

    def text(self, *names: str) -> str | None:
        for name in names:
            value = self._values.get(name.lower())
            if value is not None and not isinstance(value, dict | list) and str(value).strip():
                return str(value).strip()
        return None

    def integer(self, name: str) -> int | None:
        text = self.text(name)
        try:
            return None if text is None else int(text)
        except ValueError:
            raise SatimResponseError(f"SATIM sent a {name} that is not a number") from None

    def dinars(self, name: str) -> Decimal | None:
        centimes = self.integer(name)
        return None if centimes is None else from_centimes(centimes)

    def nested(self, name: str) -> "Fields":
        value = self._values.get(name.lower())
        return Fields(value if isinstance(value, dict) else {})


class Api:
    """The four SATIM calls, for one merchant and one terminal."""

    def __init__(
        self,
        *,
        username: str,
        password: str,
        terminal_id: str,
        base_url: str,
        endpoints: Endpoints | None,
        language: Language,
    ) -> None:
        for name, value in (
            ("username", username),
            ("password", password),
            ("terminal_id", terminal_id),
        ):
            if not value:
                raise SatimValidationError(f"{name} is empty")
        _check_url("base_url", base_url)
        self.username = username
        self.base_url = base_url.rstrip("/")
        self._password = password
        self._terminal_id = terminal_id
        self._endpoints = endpoints or Endpoints()
        self._language = _check_language(language)

    def register(
        self,
        *,
        order_number: str,
        amount: Decimal | int,
        return_url: str,
        fail_url: str | None,
        description: str | None,
        language: Language | None,
        udf1: str | None,
        extra_params: Mapping[str, str] | None,
    ) -> Call[RegisteredOrder]:
        if not re.fullmatch(r"[A-Za-z0-9]{1,10}", order_number):
            raise SatimValidationError(
                f"order_number must be 1 to 10 letters or digits: {order_number!r}"
            )
        _check_url("return_url", return_url)
        data = {
            "orderNumber": order_number,
            "amount": checked_centimes(amount),
            "currency": DZD,
            "returnUrl": return_url,
            "failUrl": return_url if fail_url is None else fail_url,
        }
        if fail_url is not None:
            _check_url("fail_url", fail_url)
        if description:
            _check_length("description", description, 512)
            data["description"] = description

        params = {
            **(extra_params or {}),
            "force_terminal_id": self._terminal_id,
            "udf1": udf1 or order_number,
        }
        for name, value in params.items():
            if name.startswith("udf"):
                _check_length(name, value, 20)
        data["jsonParams"] = json.dumps(params)
        _check_length("extra_params, once in JSON,", data["jsonParams"], 1024)
        return self._call("register", self._endpoints.register, data, _read_order, language)

    def confirm(self, order_id: str, *, language: Language | None) -> Call[Payment]:
        path = self._endpoints.confirm
        # The two known confirmation calls do not use the same name for the order id.
        id_field = "mdOrder" if path.endswith("/acknowledgeTransaction.do") else "orderId"
        return self._payment_call("confirm", path, id_field, order_id, language)

    def status(self, order_id: str, *, language: Language | None) -> Call[Payment]:
        return self._payment_call("status", self._endpoints.status, "orderId", order_id, language)

    def other_status(
        self, error: SatimApiError, order_id: str, *, language: Language | None
    ) -> Call[Payment] | None:
        """The short status call, if SATIM refused the extended one to this account: it can have
        other rights. `None` if there is nothing else to try."""
        if error.code != ACCESS_DENIED or self._endpoints.status == SHORT_STATUS:
            return None
        return self._payment_call("status", SHORT_STATUS, "orderId", order_id, language)

    def refund(self, order_id: str, amount: Decimal | int) -> Call[None]:
        data = {"orderId": _checked_order_id(order_id), "amount": checked_centimes(amount)}
        return self._call("refund", self._endpoints.refund, data, _read_refund, None)

    def _payment_call(
        self, operation: str, path: str, id_field: str, order_id: str, language: Language | None
    ) -> Call[Payment]:
        data = {id_field: _checked_order_id(order_id)}
        return self._call(
            operation,
            path,
            data,
            lambda fields: _read_payment(operation, order_id, fields),
            language,
        )

    def _call(
        self,
        operation: str,
        path: str,
        data: dict[str, str],
        parse: Callable[[Fields], T],
        language: Language | None,
    ) -> Call[T]:
        language = _check_language(language or self._language)
        credentials = {"userName": self.username, "password": self._password}
        return Call(
            operation=operation,
            url=self.base_url + path,
            data={**credentials, **data, "language": language.upper()},
            parse=parse,
        )


def _read_order(fields: Fields) -> RegisteredOrder:
    code = fields.text("errorCode") or "0"
    if code != "0":
        raise SatimApiError("register", code, fields.text("errorMessage"))
    order_id, form_url = fields.text("orderId"), fields.text("formUrl")
    if order_id is None or form_url is None:
        raise SatimResponseError("register: SATIM sent no order id or no payment page")
    return RegisteredOrder(order_id=order_id, form_url=form_url)


def _read_payment(operation: str, order_id: str, fields: Fields) -> Payment:
    code = fields.text("errorCode") or "0"
    status = fields.integer("orderStatus")
    # Code 2 means "refused card": a normal result, not an error.
    if code not in ("0", "2"):
        raise SatimApiError(operation, code, fields.text("errorMessage"))
    if code == "0" and status is None:
        raise SatimResponseError(f"{operation}: SATIM sent no order status")

    # The confirmation puts the card at the top level, the extended status in `cardAuthInfo`.
    params, card = fields.nested("params"), fields.nested("cardAuthInfo")
    deposited = fields.dinars("depositAmount")
    if deposited is None:
        deposited = fields.nested("paymentAmountInfo").dinars("depositedAmount")
    return Payment(
        order_id=order_id,
        order_number=fields.text("orderNumber"),
        status=_known_status(status),
        amount=fields.dinars("amount"),
        deposited_amount=deposited,
        currency=fields.text("currency"),
        error_code=code,
        error_message=fields.text("errorMessage"),
        action_code=fields.text("actionCode"),
        response_code=params.text("respCode"),
        message=params.text("respCode_desc") or fields.text("actionCodeDescription"),
        approval_code=fields.text("approvalCode") or card.text("approvalCode"),
        masked_card=fields.text("pan") or card.text("pan", "maskedPan"),
        paid_at=_moment(fields.text("authDateTime")),
        raw=fields.raw,
    )


def is_ambiguous(payment: Payment) -> bool:
    """Code 2 without a refused status. For some public sources the card was refused, for others
    the order was already confirmed. Only `status()` can tell."""
    return payment.error_code == "2" and payment.status not in REFUSED


def _moment(milliseconds: str | None) -> datetime | None:
    """A date we cannot read is left out: it must not hide the result of the payment."""
    try:
        since_1970 = timedelta(milliseconds=int(milliseconds or 0))
        return datetime(1970, 1, 1, tzinfo=UTC) + since_1970 if since_1970 else None
    except (ValueError, OverflowError):
        return None


def _read_refund(fields: Fields) -> None:
    code = fields.text("errorCode")
    if code is None:
        raise SatimResponseError("refund: SATIM sent no result. Check the payment before a retry")
    if code != "0":
        raise SatimApiError("refund", code, fields.text("errorMessage"))


def _known_status(code: int | None) -> OrderStatus | None:
    try:
        return None if code is None else OrderStatus(code)
    except ValueError:
        return None


def checked_centimes(amount: Decimal | int) -> str:
    centimes = to_centimes(amount)
    if centimes < MIN_CENTIMES:
        raise SatimValidationError(f"SATIM's minimum is 50 DZD, got {amount}")
    return str(centimes)


def _checked_order_id(order_id: str) -> str:
    if not order_id:
        raise SatimValidationError("order_id is empty")
    return order_id


def _check_language(language: Language) -> Language:
    if language not in get_args(Language):
        raise SatimValidationError(f"language must be 'ar', 'fr' or 'en', not {language!r}")
    return language


def _check_url(name: str, url: str) -> None:
    if not is_web_address(url):
        raise SatimValidationError(f"{name} must be a full http(s) address: {url!r}")
    _check_length(name, url, 512)


def is_web_address(url: str) -> bool:
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises if it is not a number
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def _check_length(name: str, value: str, limit: int) -> None:
    if len(value) > limit:
        raise SatimValidationError(f"{name} is too long: {len(value)} characters, maximum {limit}")
