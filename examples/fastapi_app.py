"""A FastAPI shop with one product, without a SATIM account.

    uv run python -m satim.fake
    uv run --with uvicorn uvicorn --app-dir examples fastapi_app:app

Then open http://127.0.0.1:8000
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from satim import AsyncSatimClient, Payment, SatimError, new_order_number
from satim.fastapi import satim_router

PRICE = 1500
orders: dict[str, str] = {}  # your database: the SATIM order and its state

satim = AsyncSatimClient(
    username="fake",
    password="fake",  # noqa: S106 - the fake server
    terminal_id="E000000001",
    base_url="http://127.0.0.1:8765/payment/rest",
)


def on_result(payment: Payment) -> None:
    if orders.get(payment.order_id) != "waiting":
        return  # already done: this function can be called several times
    if payment.is_paid and payment.amount == PRICE:
        orders[payment.order_id] = "delivered"
    elif payment.is_refused:
        orders[payment.order_id] = "refused"


async def check_unfinished_orders() -> None:
    """For the customers who pay and never come back."""
    while True:
        await asyncio.sleep(60)
        for order_id in [key for key, state in orders.items() if state == "waiting"]:
            try:
                on_result(await satim.confirm(order_id))
            except SatimError as error:
                print(f"{order_id}: {error}")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    task = asyncio.create_task(check_unfinished_orders())
    yield
    task.cancel()
    await satim.aclose()


app = FastAPI(lifespan=lifespan)
app.include_router(
    satim_router(satim, merchant="Librairie El Kitab", on_result=on_result), prefix="/payments"
)


@app.get("/")
def shop() -> HTMLResponse:
    return HTMLResponse(f'<form method="post" action="/buy"><button>Buy: {PRICE} DZD</button>')


@app.post("/buy")
async def buy(request: Request) -> RedirectResponse:
    order = await satim.register(
        order_number=new_order_number(),
        amount=PRICE,
        return_url=str(request.url_for("satim_return")),
    )
    orders[order.order_id] = "waiting"
    return RedirectResponse(order.form_url, status_code=303)
