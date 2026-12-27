"""The FastAPI and Flask routes give the same pages: the same tests run on both."""

import asyncio
import io
from collections.abc import Callable
from decimal import Decimal
from typing import Any, Protocol

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from flask import Flask, redirect
from pypdf import PdfReader
from werkzeug.exceptions import Conflict

from satim import AsyncSatimClient, Endpoints, Payment, SatimClient
from satim.fake import FakeSatim, Refusal
from satim.fake._orders import Outcome
from satim.fastapi import satim_router
from satim.flask import satim_blueprint
from satim.models import OrderStatus
from tests.conftest import Line

SETTINGS: dict[str, Any] = {
    "username": "fake",
    "password": "fake",
    "terminal_id": "E000000001",
    "base_url": "http://satim.test/payment/rest",
}
Get = Callable[[str], httpx.Response]


class AsyncLine(httpx.AsyncBaseTransport):
    def __init__(self, line: Line) -> None:
        self._line = line

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await request.aread()
        answer = self._line.handle_request(request)
        return httpx.Response(answer.status_code, headers=answer.headers, content=answer.read())


def call(app: FastAPI, url: str) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://shop.test") as client:
            return await client.get(url)

    return asyncio.run(send())


class MakeShop(Protocol):
    def __call__(
        self,
        on_result: Callable[[Payment], Any],
        endpoints: Endpoints | None = None,
        **options: Any,
    ) -> Get: ...


@pytest.fixture(params=["fastapi", "flask"])
def make_shop(request: pytest.FixtureRequest, line: Line) -> MakeShop:
    def fastapi(
        on_result: Callable[[Payment], Any], endpoints: Endpoints | None = None, **options: Any
    ) -> Get:
        http = httpx.AsyncClient(transport=AsyncLine(line))
        satim = AsyncSatimClient(**SETTINGS, http_client=http, endpoints=endpoints)
        app = FastAPI()
        router = satim_router(satim, merchant="El Kitab", on_result=on_result, **options)
        app.include_router(router, prefix="/payments")
        return lambda url: call(app, url)

    def flask(
        on_result: Callable[[Payment], Any], endpoints: Endpoints | None = None, **options: Any
    ) -> Get:
        http = httpx.Client(transport=line)
        satim = SatimClient(**SETTINGS, http_client=http, endpoints=endpoints)
        app = Flask("shop")
        blueprint = satim_blueprint(satim, merchant="El Kitab", on_result=on_result, **options)
        app.register_blueprint(blueprint, url_prefix="/payments")
        client = httpx.Client(transport=httpx.WSGITransport(app=app), base_url="http://shop.test")
        return lambda url: client.get(url)

    return {"fastapi": fastapi, "flask": flask}[request.param]


@pytest.fixture
def order(satim: SatimClient) -> str:
    return_url = "http://shop.test/payments/return"
    return satim.register(order_number="A1", amount=1500, return_url=return_url).order_id


def test_paid(make_shop: MakeShop, fake: FakeSatim, order: str) -> None:
    results: list[Payment] = []
    get = make_shop(results.append)
    page = get(fake.pay(order).replace("lang=fr", "lang=en"))
    assert page.status_code == 200
    for text in ("Payment accepted", "El Kitab", "1,500.00", order, "3020", 'dir="ltr"'):
        assert text in page.text
    assert page.headers["Cache-Control"] == "no-store"
    assert [(result.is_paid, result.amount) for result in results] == [(True, Decimal(1500))]

    pdf = get(f"/payments/receipt.pdf?orderId={order}&lang=en")
    assert pdf.headers["Content-Type"] == "application/pdf"
    assert 'filename="receipt-A1.pdf"' in pdf.headers["Content-Disposition"]
    assert "1,500.00" in PdfReader(io.BytesIO(pdf.content)).pages[0].extract_text()
    assert f'href="receipt.pdf?orderId={order}&amp;lang=en"' in page.text


def test_refused(make_shop: MakeShop, fake: FakeSatim, order: str) -> None:
    results: list[Payment] = []
    get = make_shop(results.append)
    page = get(fake.refuse(order, Refusal.EXPIRED_CARD).replace("lang=fr", "lang=ar"))
    assert 'dir="rtl"' in page.text
    assert "3020" in page.text
    assert [result.is_refused for result in results] == [True]
    assert get(f"/payments/receipt.pdf?orderId={order}").status_code == 404


def test_refused_when_satim_text_says_accepted(
    make_shop: MakeShop, fake: FakeSatim, order: str
) -> None:
    get = make_shop(lambda payment: None)
    finished = fake._book.finish(
        order,
        OrderStatus.REVERSED,
        Outcome(
            "00",
            0,
            {
                "EN": "Your payment was accepted",
                "FR": "Votre paiement a été accepté",
                "AR": "تم قبول الدفع",
            },
        ),
    )
    page = get(finished.return_address.removeprefix("http://satim.test"))
    assert "Paiement refusé" in page.text
    assert "Votre transaction a été rejetée." in page.text
    assert "Votre paiement a été accepté" not in page.text


def test_not_paid_yet(make_shop: MakeShop, order: str) -> None:
    results: list[Payment] = []
    get = make_shop(results.append, language="fr")
    page = get(f"/payments/return?orderId={order}&lang=<script>")
    assert "Paiement en cours de vérification" in page.text
    assert 'http-equiv="refresh"' in page.text
    assert results == []


def test_satim_is_down(make_shop: MakeShop, fake: FakeSatim, line: Line, order: str) -> None:
    get = make_shop(lambda payment: None)
    url = fake.pay(order)
    line.is_cut = True
    assert 'http-equiv="refresh"' in get(url).text
    assert get(f"/payments/receipt.pdf?orderId={order}").status_code == 503
    line.is_cut = False
    assert "Paiement accepté" in get(url).text


def test_wrong_addresses(make_shop: MakeShop) -> None:
    get = make_shop(lambda payment: None)
    for path in ("return", "receipt.pdf"):
        assert get(f"/payments/{path}").status_code in (400, 422)
        assert get(f"/payments/{path}?orderId=unknown").status_code == 404


def test_if_the_shop_fails_the_customer_does_not_see_paid(
    make_shop: MakeShop, fake: FakeSatim, order: str
) -> None:
    def broken(payment: Payment) -> None:
        raise RuntimeError("the shop has a bug")

    page = make_shop(broken)(fake.pay(order))
    assert page.status_code == 500
    assert "Ne payez pas une deuxième fois" in page.text


@pytest.mark.parametrize(
    ("make_shop", "error"),
    [("fastapi", HTTPException(409)), ("flask", Conflict())],
    indirect=["make_shop"],
)
def test_your_own_http_error(
    make_shop: MakeShop, error: Exception, fake: FakeSatim, order: str
) -> None:
    def refuse(payment: Payment) -> None:
        raise error

    assert make_shop(refuse)(fake.pay(order)).status_code == 409


def test_the_receipt_never_invents_a_date(make_shop: MakeShop, fake: FakeSatim, order: str) -> None:
    get = make_shop(lambda payment: None, endpoints=Endpoints(status="/getOrderStatus.do"))
    page = get(fake.pay(order)).text
    assert "Paiement accepté" in page
    assert "Date" not in page


@pytest.mark.parametrize(
    ("make_shop", "response"),
    [("fastapi", RedirectResponse("/thanks", 303)), ("flask", redirect("/thanks", 303))],
    indirect=["make_shop"],
)
def test_your_own_page(make_shop: MakeShop, response: Any, fake: FakeSatim, order: str) -> None:
    answer = make_shop(lambda payment: response)(fake.pay(order))
    assert (answer.status_code, answer.headers["Location"]) == (303, "/thanks")


def test_an_async_callback(fake: FakeSatim, line: Line, order: str) -> None:
    results: list[Payment] = []

    class Shop:
        async def __call__(self, payment: Payment) -> None:
            results.append(payment)

        async def method(self, payment: Payment) -> None:
            results.append(payment)

    fake.pay(order)
    for callback in (Shop(), Shop().method):
        http = httpx.AsyncClient(transport=AsyncLine(line))
        satim = AsyncSatimClient(**SETTINGS, http_client=http)
        app = FastAPI()
        app.include_router(satim_router(satim, merchant="El Kitab", on_result=callback))
        assert call(app, f"/return?orderId={order}").status_code == 200
    assert len(results) == 2
