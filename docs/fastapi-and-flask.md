# FastAPI and Flask

The package gives you two routes:

- **the page where the customer comes back**: it asks SATIM for the result, tells your code, then shows the receipt or the reason of the refusal, in Arabic, French or English;
- **the PDF receipt**.

Call `new_order_number()` for each payment attempt. The 10 random characters can repeat, so enforce uniqueness in your database.

Orders stay in your own database. Complete examples: [`examples/fastapi_app.py`](../examples/fastapi_app.py) and [`examples/flask_app.py`](../examples/flask_app.py).

## FastAPI

```bash
pip install "satim-python[fastapi]"
```

```python
from satim import AsyncSatimClient, Payment, new_order_number
from satim.fastapi import satim_router

satim = AsyncSatimClient(username="...", password="...", terminal_id="...", base_url="...")


async def on_result(payment: Payment) -> None:
    order = await get_order(payment.order_id)
    if payment.is_paid and payment.amount == order.total:
        await deliver_once(order)


app.include_router(satim_router(satim, merchant="My shop", on_result=on_result), prefix="/payments")


@app.post("/buy")
async def buy(request: Request):
    registered = await satim.register(
        order_number=new_order_number(),
        amount=1500,
        return_url=str(request.url_for("satim_return")),
    )
    ...  # save registered.order_id with your order
    return RedirectResponse(registered.form_url, status_code=303)
```

`on_result` can be `async def` or `def`. If it fails, the customer reads that the payment is being checked, with the status 500, and the page asks again after 10 seconds.

## Flask

```bash
pip install "satim-python[flask]"
```

```python
from satim import Payment, SatimClient, new_order_number
from satim.flask import satim_blueprint

satim = SatimClient(username="...", password="...", terminal_id="...", base_url="...")


def on_result(payment: Payment) -> None:
    order = get_order(payment.order_id)
    if payment.is_paid and payment.amount == order.total:
        deliver_once(order)


app.register_blueprint(
    satim_blueprint(satim, merchant="My shop", on_result=on_result), url_prefix="/payments"
)


@app.post("/buy")
def buy():
    registered = satim.register(
        order_number=new_order_number(),
        amount=1500,
        return_url=url_for("satim.result", _external=True),
    )
    ...  # save registered.order_id with your order
    return redirect(registered.form_url, 303)
```

## Three rules for `on_result`

1. **It is called several times for the same payment**, each time the customer reloads the page. Deliver only once: change the state of your order with a condition, such as `UPDATE orders SET state = 'paid' WHERE id = ? AND state = 'waiting'`, and go on only if a row changed.
2. **Compare the amount** with your own order.
3. **Look at the state.** It gets paid, refused and refunded payments: `payment.is_paid`, `payment.is_refused`, `payment.is_refunded`.

If it raises, the customer gets an error page and not a receipt; the next call tries again.

It may return a response, such as a redirection to your own page. Otherwise the ready-made page is shown.

## The customers who never come back

Some customers pay and close the page. SATIM does not call your app, and it cancels a payment that nobody confirms. So check your unfinished orders every minute, with the same function:

```python
for order_id in unfinished_order_ids():
    try:
        on_result(satim.confirm(order_id))
    except SatimError:
        logger.exception("order %s", order_id)  # the next round tries again
```

Both examples show where to run it.

## What stays yours

- **The checkout page.** SATIM wants the total, the terms to accept, a captcha and its toll-free number (3020) on it.
- **The receipt by e-mail.** `Receipt.of(...)` in `satim.receipts` makes the PDF, and you send it:

```python
from satim.receipts import Receipt

paid_at = satim.status(payment.order_id).paid_at  # only `status()` gives the date
receipt = Receipt.of(payment, merchant="My shop", paid_at=paid_at, language="fr")
attachment = receipt.pdf()
```

- **Refunds.** `satim.refund(order_id, 500)`. If it raises `SatimConnectionError` or `SatimResponseError`, the money may have gone back: read `satim.status(order_id)` before you try again. The [Django app](django.md) does this for you.
