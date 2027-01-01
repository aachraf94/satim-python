"""Whole payments: the real client against the fake server."""

import asyncio
from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import Any

import httpx
import pytest

from satim import (
    AsyncSatimClient,
    Endpoints,
    OrderStatus,
    RegisteredOrder,
    SatimApiError,
    SatimClient,
)
from satim.fake import FakeSatim, Refusal

SHOP = "https://shop.test/return?cart=7"
OLD_CALLS = Endpoints(confirm="/confirmOrder.do", status="/getOrderStatus.do")


class Clock:
    now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def fake(clock: Clock) -> FakeSatim:  # with a clock, unlike the one in `conftest.py`
    return FakeSatim(timeout=600, clock=clock)


def connect(fake: FakeSatim, **changes: Any) -> SatimClient:
    """Call the fake server in memory, without a port."""
    settings: dict[str, Any] = {
        "username": "fake",
        "password": "fake",
        "terminal_id": "E000000001",
        "base_url": "http://satim.test/payment/rest",
        "http_client": httpx.Client(transport=httpx.WSGITransport(app=fake)),
    }
    return SatimClient(**(settings | changes))


@pytest.fixture(params=[Endpoints(), OLD_CALLS], ids=["new calls", "old calls"])
def satim(fake: FakeSatim, request: pytest.FixtureRequest) -> SatimClient:
    return connect(fake, endpoints=request.param)


@pytest.fixture
def browser(fake: FakeSatim) -> Iterator[httpx.Client]:
    with httpx.Client(transport=httpx.WSGITransport(app=fake)) as client:
        yield client


def new_order(satim: SatimClient, **changes: Any) -> RegisteredOrder:
    data: dict[str, Any] = {"order_number": "CMD1", "amount": 1500, "return_url": SHOP}
    return satim.register(**(data | changes))


def test_accepted_payment(fake: FakeSatim, satim: SatimClient) -> None:
    order = new_order(satim)
    assert order.form_url.startswith("http://satim.test/payment/page?mdOrder=")
    assert satim.confirm(order.order_id).is_pending

    back = httpx.URL(fake.pay(order.order_id))
    assert dict(back.params) == {"cart": "7", "orderId": order.order_id, "lang": "fr"}

    for payment in (satim.confirm(order.order_id), satim.status(order.order_id)):
        assert payment.is_paid
        assert payment.amount == Decimal(1500)
        assert payment.order_number == "CMD1"
        assert payment.message == "Votre paiement a été accepté"
        assert payment.approval_code
        assert payment.masked_card


@pytest.mark.parametrize("reason", Refusal)
def test_refused_payment(fake: FakeSatim, satim: SatimClient, reason: Refusal) -> None:
    order = new_order(satim, fail_url="https://shop.test/failed", language="en")
    assert fake.refuse(order.order_id, reason).startswith("https://shop.test/failed?orderId=")
    for ask in (satim.confirm, satim.status):
        payment = ask(order.order_id, language="en")
        assert payment.is_refused
        assert payment.message == reason.value.messages["EN"]


def test_the_answer_is_in_the_language_of_the_question(fake: FakeSatim) -> None:
    satim = connect(fake, language="ar")
    order = new_order(satim)
    fake.pay(order.order_id)
    assert satim.confirm(order.order_id).message == "تم قبول الدفع"
    assert satim.confirm(order.order_id, language="en").message == "Your payment was accepted"


def test_abandoned_order_expires(satim: SatimClient, clock: Clock) -> None:
    order = new_order(satim)
    clock.now += 599
    assert satim.confirm(order.order_id).is_pending
    clock.now += 1
    payment = satim.confirm(order.order_id)
    assert payment.is_refused
    assert payment.action_code == "-2007"


def test_a_payment_nobody_confirms_is_cancelled(
    fake: FakeSatim, satim: SatimClient, clock: Clock
) -> None:
    order = new_order(satim)
    fake.pay(order.order_id)
    clock.now += 599
    assert satim.status(order.order_id).is_paid  # reading is not confirming
    clock.now += 1
    payment = satim.confirm(order.order_id)
    assert payment.status is OrderStatus.REVERSED
    assert payment.is_refused


def test_a_confirmed_payment_is_kept(fake: FakeSatim, satim: SatimClient, clock: Clock) -> None:
    order = new_order(satim)
    fake.pay(order.order_id)
    assert satim.confirm(order.order_id).is_paid
    clock.now += 10_000
    assert satim.confirm(order.order_id).is_paid
    with pytest.raises(ValueError, match="already finished"):
        fake.expire(order.order_id)


def test_expire_skips_the_wait(fake: FakeSatim, satim: SatimClient) -> None:
    unpaid, paid = new_order(satim), new_order(satim, order_number="CMD2")
    fake.pay(paid.order_id)
    fake.expire(unpaid.order_id)
    fake.expire(paid.order_id)
    assert satim.confirm(unpaid.order_id).status is OrderStatus.DECLINED
    assert satim.confirm(paid.order_id).status is OrderStatus.REVERSED


def test_refunds_stop_at_the_amount_paid(fake: FakeSatim, satim: SatimClient) -> None:
    order = new_order(satim)
    with pytest.raises(SatimApiError, match="code 7"):
        satim.refund(order.order_id, 500)
    fake.pay(order.order_id)
    satim.refund(order.order_id, 500)
    payment = satim.confirm(order.order_id)
    assert payment.is_refunded
    assert (payment.amount, payment.deposited_amount) == (Decimal(1500), Decimal(1000))
    with pytest.raises(SatimApiError, match="code 5"):
        satim.refund(order.order_id, Decimal("1000.01"))
    satim.refund(order.order_id, 1000)
    assert satim.confirm(order.order_id).deposited_amount == 0


def test_an_order_number_is_used_once(satim: SatimClient) -> None:
    new_order(satim)
    with pytest.raises(SatimApiError, match="code 1"):
        new_order(satim)


@pytest.mark.parametrize(
    "wrong", [{"username": "x"}, {"password": "x"}, {"terminal_id": "x"}], ids=str
)
def test_wrong_credentials(fake: FakeSatim, wrong: dict[str, str]) -> None:
    with pytest.raises(SatimApiError, match="code 5"):
        new_order(connect(fake, **wrong))


def test_unknown_order(fake: FakeSatim, satim: SatimClient) -> None:
    actions: list[Callable[[str], object]] = [
        satim.confirm,
        satim.status,
        lambda order_id: satim.refund(order_id, 50),
    ]
    for action in actions:
        with pytest.raises(SatimApiError, match="code 6"):
            action("unknown")
    with pytest.raises(ValueError, match="unknown order"):
        fake.pay("unknown")


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"amount": ""}, 4),
        ({"currency": "978"}, 3),
        ({"amount": "4999"}, 5),
        ({"amount": "1500.00"}, 5),
        ({"orderNumber": "12345678901"}, 5),
        ({"returnUrl": "javascript:alert(1)"}, 5),
        ({"language": "DE"}, 5),
        ({"jsonParams": "{}"}, 5),
        ({"jsonParams": "not json"}, 5),
        ({"jsonParams": '{"force_terminal_id": "E000000001"}'}, 5),
    ],
)
def test_the_fake_checks_what_other_clients_send(
    browser: httpx.Client, change: dict[str, str], code: int
) -> None:
    fields = {
        "userName": "fake",
        "password": "fake",
        "orderNumber": "CMD1",
        "amount": "150000",
        "currency": "012",
        "returnUrl": SHOP,
        "language": "FR",
        "jsonParams": '{"force_terminal_id": "E000000001", "udf1": "CMD1"}',
    }
    url = "http://satim.test/payment/rest/register.do"
    assert browser.get(url, params=fields | change).json()["errorCode"] == code
    assert browser.get(url, params=fields).json()["errorCode"] == 0


@pytest.mark.parametrize(
    ("form", "status", "state"),
    [
        ({"action": "pay"}, 303, "is_paid"),
        ({"action": "pay_and_leave"}, 200, "is_paid"),
        ({"action": "refuse", "reason": "blocked_card"}, 303, "is_refused"),
        ({"action": "leave"}, 200, "is_pending"),
        ({"action": "other"}, 400, "is_pending"),
    ],
)
def test_buttons_of_the_payment_page(
    satim: SatimClient, browser: httpx.Client, form: dict[str, str], status: int, state: str
) -> None:
    order = new_order(satim)
    page = browser.get(order.form_url)
    assert page.status_code == 200
    assert "1 500.00 DZD" in page.text
    url = page.url.copy_with(query=None)
    answer = browser.post(url, data={"mdOrder": order.order_id, **form})
    assert answer.status_code == status
    assert ("location" in answer.headers) == (status == 303)
    assert getattr(satim.confirm(order.order_id), state)


def test_a_finished_order_cannot_be_paid_again(
    fake: FakeSatim, satim: SatimClient, browser: httpx.Client
) -> None:
    order = new_order(satim)
    fake.refuse(order.order_id)
    assert browser.get(order.form_url).status_code == 409
    with pytest.raises(ValueError, match="already finished"):
        fake.pay(order.order_id)


def test_pages_escape_what_the_shop_sends(satim: SatimClient, browser: httpx.Client) -> None:
    order = new_order(satim, description="<script>alert(1)</script> $title")
    for url in (order.form_url, "http://satim.test/"):
        assert "<script" not in browser.get(url).text
    assert "&lt;script&gt;alert(1)&lt;/script&gt; $title" in browser.get(order.form_url).text


def test_the_page_never_asks_for_a_card(satim: SatimClient, browser: httpx.Client) -> None:
    page = browser.get(new_order(satim).form_url).text
    assert "Fake SATIM server" in page
    assert page.count("<input") == page.count('type="hidden"')


def test_other_addresses(browser: httpx.Client) -> None:
    for path in ("/unknown", "/payment/rest/unknown.do", "/payment/page?mdOrder=unknown"):
        assert browser.get(f"http://satim.test{path}").status_code == 404
    assert browser.put("http://satim.test/").status_code == 405
    assert browser.post("http://satim.test/", content=b"x" * 70_000).status_code == 413
    for length in ("abc", "-5"):
        answer = browser.post("http://satim.test/", headers={"Content-Length": length})
        assert answer.status_code == 400


def test_on_a_real_port() -> None:
    with FakeSatim() as fake, SatimClient(**fake.settings) as satim:
        order = new_order(satim)
        assert httpx.get(order.form_url).status_code == 200
        fake.pay(order.order_id)
        assert satim.confirm(order.order_id).is_paid
        with pytest.raises(RuntimeError, match="already running"):
            fake.start()
    with pytest.raises(RuntimeError, match="not running"):
        _ = fake.settings


def test_async_payments_at_the_same_time() -> None:
    async def pay_one(satim: AsyncSatimClient, fake: FakeSatim, number: int) -> bool:
        order = await satim.register(order_number=str(number), amount=100, return_url=SHOP)
        fake.pay(order.order_id)
        payment = await satim.confirm(order.order_id)
        await satim.refund(order.order_id, 100)
        return payment.is_paid and (await satim.status(order.order_id)).is_refunded

    async def scenario(fake: FakeSatim) -> list[bool]:
        async with AsyncSatimClient(**fake.settings) as satim:
            return await asyncio.gather(*(pay_one(satim, fake, number) for number in range(10)))

    with FakeSatim() as fake:
        assert asyncio.run(scenario(fake)) == [True] * 10


def test_calls_that_the_account_may_not_use() -> None:
    fake = FakeSatim(refused_calls=["/getOrderStatusExtended.do"])
    order = new_order(connect(fake))
    fake.pay(order.order_id)

    with pytest.raises(SatimApiError, match="Access denied"):
        connect(fake).status(order.order_id)
    assert connect(fake, endpoints=OLD_CALLS).status(order.order_id).is_paid
