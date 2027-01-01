"""The answers of the fake API, in the shapes shown by the public documentation."""

import json
import re
from collections.abc import Collection, Mapping
from typing import Any

from satim._api import DZD, MIN_CENTIMES, is_web_address
from satim.fake._orders import Order, OrderBook
from satim.models import OrderStatus

Answer = dict[str, Any]
Fields = Mapping[str, str]

_CARD = {"expiration": "203012", "cardholderName": "FAKE CUSTOMER"}
_MASKED_CARD = "6280****0000"
_IP = "127.0.0.1"
_REGISTER_FIELDS = (
    "userName",
    "password",
    "orderNumber",
    "amount",
    "currency",
    "returnUrl",
    "language",
    "jsonParams",
)


class FakeApi:
    def __init__(
        self,
        *,
        book: OrderBook,
        username: str,
        password: str,
        terminal_id: str,
        refused_calls: Collection[str] = (),
    ) -> None:
        self._book = book
        self._username = username
        self._password = password
        self._terminal_id = terminal_id
        self._refused_calls = frozenset(refused_calls)

    def answer(self, call: str, fields: Fields, page_url: str) -> Answer | None:
        """Returns `None` if this call does not exist."""
        if call in self._refused_calls:
            return _error(5, "Access denied")
        match call:
            case "/register.do":
                return self._register(fields, page_url)
            case "/public/acknowledgeTransaction.do":
                return self._confirm(fields, fields.get("mdOrder", ""))
            case "/confirmOrder.do":
                return self._confirm(fields, fields.get("orderId", ""))
            case "/getOrderStatus.do":
                return self._status(fields, extended=False)
            case "/getOrderStatusExtended.do":
                return self._status(fields, extended=True)
            case "/refund.do":
                return self._refund(fields)
            case _:
                return None

    def _register(self, fields: Fields, page_url: str) -> Answer:
        missing = [name for name in _REGISTER_FIELDS if not fields.get(name)]
        if missing:
            return _error(4, f"Missing field: {', '.join(missing)}")
        if not self._is_allowed(fields):
            return _error(5, "Access denied")
        if fields["currency"] != DZD:
            return _error(3, "Unknown currency")
        return_url = fields["returnUrl"]
        fail_url = fields.get("failUrl") or return_url
        params = _json_object(fields["jsonParams"])
        problem = (
            _amount_problem(fields["amount"])
            or _order_number_problem(fields["orderNumber"])
            or _language_problem(fields["language"])
            or _url_problem("returnUrl", return_url)
            or _url_problem("failUrl", fail_url)
            or self._params_problem(params)
        )
        if problem:
            return _error(5, problem)
        order = self._book.add(
            order_number=fields["orderNumber"],
            centimes=int(fields["amount"]),
            return_url=return_url,
            fail_url=fail_url,
            language=fields["language"].upper(),
            description=fields.get("description", ""),
            params={name: str(value) for name, value in params.items()},
        )
        if order is None:
            return _error(1, "Order number already used")
        form_url = f"{page_url}?mdOrder={order.order_id}&language={order.language.lower()}"
        return {"errorCode": 0, "orderId": order.order_id, "formUrl": form_url}

    def _confirm(self, fields: Fields, order_id: str) -> Answer:
        if not self._is_allowed(fields):
            return _capital_error(5, "Access denied")
        if not order_id:
            return _capital_error(5, "The order id is empty")
        order = self._book.confirm(order_id)
        if order is None:
            return _capital_error(6, "Unregistered order id")
        return _short_status(order, _language(fields, order))

    def _status(self, fields: Fields, *, extended: bool) -> Answer:
        error = _error if extended else _capital_error
        if not self._is_allowed(fields):
            return error(5, "Access denied")
        order = self._book.find(fields.get("orderId", ""))
        if order is None:
            return error(6, "Unregistered order id")
        language = _language(fields, order)
        return _extended_status(order, language) if extended else _short_status(order, language)

    def _refund(self, fields: Fields) -> Answer:
        if not self._is_allowed(fields):
            return _error(5, "Access denied")
        order = self._book.find(fields.get("orderId", ""))
        if order is None:
            return _error(6, "Unregistered order id")
        if not order.was_paid:
            return _error(7, "Payment must be in a correct state")
        problem = _amount_problem(fields.get("amount", ""))
        if problem:
            return _error(5, problem)
        if not self._book.refund(order, int(fields["amount"])):
            return _error(5, "The refund is higher than the amount left")
        return {"errorCode": 0}

    def _is_allowed(self, fields: Fields) -> bool:
        return (fields.get("userName"), fields.get("password")) == (self._username, self._password)

    def _params_problem(self, params: Answer) -> str | None:
        if params.get("force_terminal_id") != self._terminal_id:
            return "jsonParams: missing or unknown force_terminal_id"
        if not 1 <= len(str(params.get("udf1", ""))) <= 20:
            return "jsonParams: udf1 must have 1 to 20 characters"
        return None


def _error(code: int, message: str) -> Answer:
    return {"errorCode": code, "errorMessage": message}


def _capital_error(code: int, message: str) -> Answer:
    """The confirmation uses other names and types than the registration, as on the real API."""
    return {"ErrorCode": str(code), "ErrorMessage": message}


def _short_status(order: Order, language: str) -> Answer:
    message = order.outcome.messages[language]
    refused = order.status is OrderStatus.DECLINED
    answer: Answer = {
        "depositAmount": order.centimes - order.refunded_centimes if order.was_paid else 0,
        "currency": DZD,
        "actionCode": order.outcome.action_code,
        "actionCodeDescription": message,
        "ErrorCode": "2" if refused else "0",
        "ErrorMessage": "Payment is declined" if refused else "Success",
        "OrderStatus": int(order.status),
        "OrderNumber": order.order_number,
        "Amount": order.centimes,
        "Ip": _IP,
        "params": {
            "respCode": order.outcome.response_code,
            "respCode_desc": message,
            **_own_params(order),
        },
    }
    if order.was_paid:
        answer |= {**_CARD, "Pan": _MASKED_CARD, "approvalCode": order.approval_code}
    return answer


def _extended_status(order: Order, language: str) -> Answer:
    answer: Answer = {
        "errorCode": "0",
        "errorMessage": "Success",
        "orderNumber": order.order_number,
        "orderStatus": int(order.status),
        "actionCode": order.outcome.action_code,
        "actionCodeDescription": order.outcome.messages[language],
        "amount": order.centimes,
        "currency": DZD,
        "date": int(order.created_at * 1000),
        "orderDescription": order.description,
        "ip": _IP,
        "merchantOrderParams": [
            {"name": name, "value": value} for name, value in order.params.items()
        ],
        "attributes": [{"name": "mdOrder", "value": order.order_id}],
        "terminalId": order.params["force_terminal_id"],
    }
    if order.was_paid and order.finished_at is not None:
        answer["authDateTime"] = int(order.finished_at * 1000)
        answer["cardAuthInfo"] = {
            **_CARD,
            "pan": _MASKED_CARD,
            "approvalCode": order.approval_code,
        }
    return answer


def _own_params(order: Order) -> dict[str, str]:
    return {name: value for name, value in order.params.items() if name.startswith("udf")}


def _language(fields: Fields, order: Order) -> str:
    language = fields.get("language", "").upper()
    return order.language if _language_problem(language) else language


def _json_object(text: str) -> Answer:
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _amount_problem(amount: str) -> str | None:
    if not re.fullmatch(r"[0-9]{1,20}", amount):
        return "The amount must be a whole number of centimes"
    return "The minimum amount is 50 DZD (5000)" if int(amount) < MIN_CENTIMES else None


def _order_number_problem(number: str) -> str | None:
    if re.fullmatch(r"[A-Za-z0-9]{1,10}", number):
        return None
    return "The order number must have 1 to 10 letters or digits"


def _language_problem(language: str) -> str | None:
    return None if language.upper() in ("AR", "FR", "EN") else "Unknown language"


def _url_problem(name: str, url: str) -> str | None:
    if is_web_address(url) and len(url) <= 512:
        return None
    return f"{name} must be a full http(s) address"
