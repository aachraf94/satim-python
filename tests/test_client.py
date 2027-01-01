"""What goes on the wire, and how each kind of answer is read. SATIM is a small function here."""

import asyncio
import json
import logging
import traceback
from collections.abc import Callable
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qsl

import httpx
import pytest

from satim import (
    CERTIFICATION_URL,
    AsyncSatimClient,
    Endpoints,
    OrderStatus,
    Payment,
    SatimApiError,
    SatimClient,
    SatimConnectionError,
    SatimResponseError,
    SatimValidationError,
)

PASSWORD = "very-secret"
SHOP = "https://shop.test/return"
REGISTERED = {"errorCode": 0, "orderId": "abc", "formUrl": "https://satim.test/pay?mdOrder=abc"}
PAID = {
    "expiration": "202701",
    "cardholderName": "SOMEONE",
    "depositAmount": 100320,
    "currency": "012",
    "approvalCode": "913180",
    "actionCode": 0,
    "actionCodeDescription": "Accepted",
    "ErrorCode": "0",
    "ErrorMessage": "Success",
    "OrderStatus": 2,
    "OrderNumber": "CMD0000004",
    "Pan": "6280****7215",
    "Amount": 100320,
    "params": {"respCode": "00", "respCode_desc": "Votre paiement a été accepté"},
}


class Satim:
    """Answers always the same thing and remembers the requests."""

    def __init__(self, answer: Any, status: int = 200) -> None:
        self.answer = answer
        self.status = status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        if isinstance(self.answer, str):
            return httpx.Response(self.status, text=self.answer)
        return httpx.Response(self.status, json=self.answer)

    @property
    def sent(self) -> dict[str, str]:
        return dict(parse_qsl(self.requests[-1].content.decode()))


def client(satim: Satim, **options: Any) -> SatimClient:
    http = httpx.Client(transport=httpx.MockTransport(satim))
    return SatimClient(
        username="shop", password=PASSWORD, terminal_id="E1", http_client=http, **options
    )


def confirm(answer: Any) -> Payment:
    return client(Satim(answer)).confirm("abc")


def test_register_sends_the_documented_fields() -> None:
    satim = Satim(REGISTERED)
    order = client(satim).register(
        order_number="CMD1",
        amount=Decimal("806.50"),
        return_url=SHOP,
        fail_url=f"{SHOP}?failed=1",
        description="Deux billets",
        language="ar",
        extra_params={"udf2": "seat 4"},
    )
    assert (order.order_id, order.form_url) == ("abc", "https://satim.test/pay?mdOrder=abc")
    request = satim.requests[0]
    assert (request.method, str(request.url)) == ("POST", f"{CERTIFICATION_URL}/register.do")
    sent = satim.sent
    assert json.loads(sent.pop("jsonParams")) == {
        "force_terminal_id": "E1",
        "udf1": "CMD1",
        "udf2": "seat 4",
    }
    assert sent == {
        "userName": "shop",
        "password": PASSWORD,
        "orderNumber": "CMD1",
        "amount": "80650",
        "currency": "012",
        "returnUrl": SHOP,
        "failUrl": f"{SHOP}?failed=1",
        "description": "Deux billets",
        "language": "AR",
    }


def test_register_defaults_fail_url_to_return_url() -> None:
    satim = Satim(REGISTERED)
    client(satim).register(order_number="1", amount=50, return_url=SHOP)
    assert satim.sent["failUrl"] == SHOP


def test_extra_params_cannot_change_the_terminal() -> None:
    satim = Satim(REGISTERED)
    client(satim).register(
        order_number="1", amount=50, return_url=SHOP, extra_params={"force_terminal_id": "other"}
    )
    assert json.loads(satim.sent["jsonParams"])["force_terminal_id"] == "E1"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"order_number": "12345678901"}, "order_number"),
        ({"order_number": "CMD-1"}, "order_number"),
        ({"order_number": "١٢"}, "order_number"),
        ({"order_number": ""}, "order_number"),
        ({"amount": Decimal("49.99")}, "minimum is 50 DZD"),
        ({"amount": -100}, "minimum is 50 DZD"),
        ({"return_url": "/return"}, "return_url"),
        ({"return_url": "http://[broken"}, "return_url"),
        ({"return_url": f"{SHOP}?{'x' * 512}"}, "too long"),
        ({"fail_url": "javascript:alert(1)"}, "fail_url"),
        ({"description": "x" * 513}, "description"),
        ({"language": "de"}, "language"),
        ({"udf1": "x" * 21}, "udf1"),
        ({"extra_params": {"note": "x" * 1024}}, "extra_params"),
    ],
)
def test_wrong_data_is_refused_before_any_call(change: dict[str, Any], message: str) -> None:
    satim = Satim(REGISTERED)
    data: dict[str, Any] = {"order_number": "CMD1", "amount": 1500, "return_url": SHOP}
    with pytest.raises(SatimValidationError, match=message):
        client(satim).register(**(data | change))
    assert satim.requests == []


@pytest.mark.parametrize("name", ["username", "password", "terminal_id", "base_url"])
def test_a_setting_cannot_be_empty(name: str) -> None:
    settings: dict[str, Any] = {"username": "u", "password": "p", "terminal_id": "t"}
    settings[name] = ""
    with pytest.raises(SatimValidationError, match=name):
        SatimClient(**settings)


def test_a_wrong_port_is_found_at_once() -> None:
    with pytest.raises(SatimValidationError, match="base_url"):
        SatimClient(username="u", password="p", terminal_id="t", base_url="http://localhost:abc")


@pytest.mark.parametrize(
    ("path", "id_field"),
    [("/public/acknowledgeTransaction.do", "mdOrder"), ("/confirmOrder.do", "orderId")],
)
def test_each_confirmation_call_has_its_own_name_for_the_order_id(path: str, id_field: str) -> None:
    satim = Satim(PAID)
    options = {"base_url": "https://satim.test/rest/", "endpoints": Endpoints(confirm=path)}
    client(satim, **options).confirm("abc")
    assert str(satim.requests[0].url) == f"https://satim.test/rest{path}"
    assert satim.sent == {
        "userName": "shop",
        "password": PASSWORD,
        id_field: "abc",
        "language": "FR",
    }


def test_confirm_reads_a_paid_order() -> None:
    payment = confirm(PAID)
    assert payment.is_paid
    assert payment.status is OrderStatus.PAID
    assert payment.order_id == "abc"
    assert payment.order_number == "CMD0000004"
    assert payment.amount == payment.deposited_amount == Decimal("1003.20")
    assert payment.message == "Votre paiement a été accepté"
    assert (payment.response_code, payment.approval_code) == ("00", "913180")
    assert payment.masked_card == "6280****7215"


def test_status_reads_the_extended_answer() -> None:
    satim = Satim(
        {
            "errorCode": "0",
            "orderNumber": "7005",
            "orderStatus": 2,
            "actionCode": 0,
            "actionCodeDescription": "Accepted",
            "amount": 150000,
            "cardAuthInfo": {"pan": "628058**7215", "approvalCode": "222340"},
            "paymentAmountInfo": {"depositedAmount": 100000},
            "authDateTime": 1783419253424,
        }
    )
    payment = client(satim).status("abc")
    assert satim.requests[0].url.path.endswith("/getOrderStatusExtended.do")
    assert payment.is_paid
    assert (payment.amount, payment.deposited_amount) == (Decimal(1500), Decimal(1000))
    assert (payment.masked_card, payment.approval_code) == ("628058**7215", "222340")
    assert payment.message == "Accepted"
    assert str(payment.paid_at) == "2026-07-07 10:14:13.424000+00:00"


@pytest.mark.parametrize(
    ("status", "state"),
    [
        (-1, "is_refused"),
        (0, "is_pending"),
        (1, "is_pending"),
        (2, "is_paid"),
        (3, "is_refused"),
        (4, "is_refunded"),
        (5, "is_pending"),
        (6, "is_refused"),
        (99, None),
    ],
)
@pytest.mark.parametrize("as_text", [False, True])
def test_each_status_gives_one_state(status: int, state: str | None, as_text: bool) -> None:
    payment = confirm(PAID | {"OrderStatus": str(status) if as_text else status})
    states = [
        n for n in ("is_paid", "is_pending", "is_refused", "is_refunded") if getattr(payment, n)
    ]
    assert states == ([state] if state else [])


def test_a_refused_card_is_a_result_not_an_error() -> None:
    payment = confirm({"ErrorCode": 2, "ErrorMessage": "Payment is declined"})
    assert payment.is_refused
    assert payment.status is None


def test_a_contradictory_answer_is_neither_paid_nor_refused() -> None:
    payment = confirm(PAID | {"ErrorCode": "2"})
    assert not payment.is_paid
    assert not payment.is_refused


@pytest.mark.parametrize("first", [{"ErrorCode": "2"}, {"ErrorCode": "2", "OrderStatus": 0}])
@pytest.mark.parametrize(
    ("second", "state"),
    [
        ({"errorCode": "0", "orderStatus": 2}, "is_paid"),
        ({"errorCode": "0", "orderStatus": 0}, "is_pending"),
        ({"errorCode": "0", "orderStatus": 6}, "is_refused"),
        ({"errorCode": "2"}, "is_refused"),
    ],
)
def test_code_2_may_mean_already_confirmed(
    first: dict[str, Any], second: dict[str, Any], state: str
) -> None:
    def satim(request: httpx.Request) -> httpx.Response:
        is_status = request.url.path.endswith("/getOrderStatusExtended.do")
        return httpx.Response(200, json=second if is_status else first)

    settings: dict[str, Any] = {"username": "shop", "password": PASSWORD, "terminal_id": "E1"}

    async def confirm_async() -> Payment:
        http = httpx.AsyncClient(transport=httpx.MockTransport(satim))
        async with http, AsyncSatimClient(**settings, http_client=http) as client:
            return await client.confirm("abc")

    http = httpx.Client(transport=httpx.MockTransport(satim))
    for payment in (
        SatimClient(**settings, http_client=http).confirm("abc"),
        asyncio.run(confirm_async()),
    ):
        states = ("is_paid", "is_pending", "is_refused", "is_refunded")
        assert [name for name in states if getattr(payment, name)] == [state]


DENIED = {"errorCode": "5", "errorMessage": "Access denied"}


def confirm_both_ways(
    answers: dict[str, dict[str, Any]], **changes: Any
) -> tuple[list[Payment | SatimApiError], list[str]]:
    """What the two clients return or raise, and the calls they made."""
    calls: list[str] = []

    def satim(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, json=answers[calls[-1]])

    settings: dict[str, Any] = {"username": "shop", "password": PASSWORD, "terminal_id": "E1"}
    settings |= changes

    async def confirm_async() -> Payment:
        http = httpx.AsyncClient(transport=httpx.MockTransport(satim))
        async with http, AsyncSatimClient(**settings, http_client=http) as client:
            return await client.confirm("abc")

    def confirm_sync() -> Payment:
        http = httpx.Client(transport=httpx.MockTransport(satim))
        return SatimClient(**settings, http_client=http).confirm("abc")

    def confirm_in_a_loop() -> Payment:
        return asyncio.run(confirm_async())

    results: list[Payment | SatimApiError] = []
    for confirm_once in (confirm_sync, confirm_in_a_loop):
        try:
            results.append(confirm_once())
        except SatimApiError as error:
            results.append(error)
    return results, calls


@pytest.mark.parametrize(("status", "state"), [(2, "is_paid"), (6, "is_refused")])
def test_a_denied_extended_status_falls_back_to_the_short_one(status: int, state: str) -> None:
    results, calls = confirm_both_ways(
        {
            "acknowledgeTransaction.do": {"ErrorCode": "2"},
            "getOrderStatusExtended.do": DENIED,
            "getOrderStatus.do": {"ErrorCode": "0", "OrderStatus": status},
        }
    )
    assert [getattr(payment, state) for payment in results] == [True, True]
    once = ["acknowledgeTransaction.do", "getOrderStatusExtended.do", "getOrderStatus.do"]
    assert calls == once * 2


def test_an_account_that_cannot_read_a_status_gets_a_clear_error() -> None:
    results, _ = confirm_both_ways(
        {
            "acknowledgeTransaction.do": {"ErrorCode": "2"},
            "getOrderStatusExtended.do": DENIED,
            "getOrderStatus.do": DENIED,
        }
    )
    for error in results:
        assert isinstance(error, SatimApiError)
        assert (error.operation, error.code) == ("status", "5")
        assert "may not read a status: see `endpoints`" in str(error)


@pytest.mark.parametrize(
    ("answer", "changes"),
    [
        ({"errorCode": "6"}, {}),
        (DENIED, {"endpoints": Endpoints(status="/getOrderStatus.do")}),
    ],
)
def test_no_second_status_call_when_it_cannot_help(
    answer: dict[str, Any], changes: dict[str, Any]
) -> None:
    results, calls = confirm_both_ways(
        {
            "acknowledgeTransaction.do": {"ErrorCode": "2"},
            "getOrderStatusExtended.do": answer,
            "getOrderStatus.do": answer,
        },
        **changes,
    )
    assert all(isinstance(error, SatimApiError) for error in results)
    assert len(calls) == 4


def test_a_refused_card_needs_one_call_only() -> None:
    satim = Satim({"ErrorCode": "2", "OrderStatus": 6})
    assert client(satim).confirm("abc").is_refused
    assert len(satim.requests) == 1


@pytest.mark.parametrize("date", [10**18, "26/12/2026", "", 0])
def test_a_strange_date_does_not_hide_the_result(date: Any) -> None:
    payment = confirm(PAID | {"authDateTime": date})
    assert payment.is_paid
    assert payment.paid_at is None


def test_an_empty_message_falls_back_to_the_action_code_text() -> None:
    assert confirm(PAID | {"params": {"respCode_desc": ""}}).message == "Accepted"


Action = Callable[[SatimClient], object]


def register(satim: SatimClient) -> object:
    return satim.register(order_number="1", amount=50, return_url=SHOP)


def refund(satim: SatimClient) -> None:
    satim.refund("abc", 50)


def ask(satim: SatimClient) -> object:
    return satim.confirm("abc")


@pytest.mark.parametrize(
    ("action", "answer", "code", "text"),
    [
        (register, {"errorCode": "1", "errorMessage": "Duplicate"}, "1", "Duplicate.*new one"),
        (register, {"errorCode": 5}, "5", "login or password"),
        (ask, {"ErrorCode": "6"}, "6", "does not know"),
        (ask, PAID | {"ErrorCode": "7"}, "7", "system error"),
        (refund, {"errorCode": 7}, "7", "cannot be refunded"),
    ],
)
def test_errors_from_satim(action: Action, answer: dict[str, Any], code: str, text: str) -> None:
    with pytest.raises(SatimApiError, match=text) as caught:
        action(client(Satim(answer)))
    assert caught.value.code == code


@pytest.mark.parametrize("action", [register, refund, ask])
@pytest.mark.parametrize("answer", ["<html>Maintenance</html>", "", [], {}, "null"])
def test_an_unreadable_answer_is_never_a_success(action: Action, answer: Any) -> None:
    with pytest.raises(SatimResponseError):
        action(client(Satim(answer)))


@pytest.mark.parametrize("status", [302, 404, 500])
def test_http_errors(status: int) -> None:
    with pytest.raises(SatimResponseError, match=f"HTTP {status}"):
        refund(client(Satim({"errorCode": 0}, status)))


def test_refund_sends_centimes() -> None:
    satim = Satim({"errorCode": 0})
    client(satim).refund("abc", 500)
    assert (satim.sent["orderId"], satim.sent["amount"]) == ("abc", "50000")


def test_a_refund_is_never_sent_twice() -> None:
    satim = Satim(httpx.ReadTimeout("too slow"))
    with pytest.raises(SatimConnectionError, match="refund: no answer"):
        refund(client(satim))
    assert len(satim.requests) == 1


@pytest.mark.parametrize("answer", [REGISTERED, "<html>", httpx.ConnectError("no network")])
def test_the_password_never_leaks(answer: Any, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    satim = client(Satim(answer))
    shown = repr(satim)
    try:
        register(satim)
    except (SatimResponseError, SatimConnectionError) as error:
        shown += repr(error) + "".join(traceback.format_exception(error))
    call = satim._api.confirm("abc", language=None)
    assert PASSWORD in call.data.values()
    assert PASSWORD not in shown + repr(call) + caplog.text


def test_the_card_data_is_hidden_from_repr() -> None:
    payment = confirm(PAID)
    assert payment.raw["cardholderName"] == "SOMEONE"
    assert "SOMEONE" not in repr(payment)
    assert "202701" not in repr(payment)


def test_only_our_own_http_client_is_closed() -> None:
    http = httpx.Client()
    settings: dict[str, Any] = {"username": "u", "password": "p", "terminal_id": "t"}
    with SatimClient(**settings, http_client=http):
        pass
    assert not http.is_closed
    http.close()
    with SatimClient(**settings) as own:
        pass
    assert own._http.is_closed


def test_the_async_client_raises_the_same_errors() -> None:
    async def scenario(answer: Any) -> None:
        http = httpx.AsyncClient(transport=httpx.MockTransport(Satim(answer)))
        async with (
            http,
            AsyncSatimClient(
                username="shop", password=PASSWORD, terminal_id="E1", http_client=http
            ) as satim,
        ):
            assert PASSWORD not in repr(satim)
            await satim.confirm("abc")

    with pytest.raises(SatimApiError):
        asyncio.run(scenario({"ErrorCode": "5"}))
    with pytest.raises(SatimConnectionError):
        asyncio.run(scenario(httpx.ConnectTimeout("")))
