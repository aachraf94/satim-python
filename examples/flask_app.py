"""A Flask shop with one product, without a SATIM account.

    uv run python -m satim.fake
    uv run flask --app examples/flask_app.py run

Then open http://127.0.0.1:5000. `flask --app examples/flask_app.py check-orders` looks for the
customers who paid and never came back: run it every minute.
"""

import sqlite3

from flask import Flask, redirect, url_for
from flask.typing import ResponseReturnValue

from satim import Payment, SatimClient, SatimError, new_order_number
from satim.flask import satim_blueprint

PRICE = 1500
DATABASE = "flask_shop.sqlite3"

satim = SatimClient(
    username="fake",
    password="fake",  # noqa: S106 - the fake server
    terminal_id="E000000001",
    base_url="http://127.0.0.1:8765/payment/rest",
)


def database() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE, isolation_level=None)  # saves each query
    connection.execute("CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, state TEXT)")
    return connection


def on_result(payment: Payment) -> None:
    if payment.is_paid and payment.amount == PRICE:
        state = "delivered"
    elif payment.is_refused:
        state = "refused"
    else:
        return
    # This function can be called several times. Only the first call finds "waiting".
    query = "UPDATE orders SET state = ? WHERE id = ? AND state = 'waiting'"
    if database().execute(query, (state, payment.order_id)).rowcount:
        print(f"{payment.order_id}: {state}")


app = Flask(__name__)
app.register_blueprint(
    satim_blueprint(satim, merchant="Librairie El Kitab", on_result=on_result),
    url_prefix="/payments",
)


@app.get("/")
def shop() -> str:
    return f'<form method="post" action="/buy"><button>Buy: {PRICE} DZD</button></form>'


@app.post("/buy")
def buy() -> ResponseReturnValue:
    order = satim.register(
        order_number=new_order_number(),
        amount=PRICE,
        return_url=url_for("satim.result", _external=True),
    )
    database().execute("INSERT INTO orders VALUES (?, 'waiting')", (order.order_id,))
    return redirect(order.form_url, 303)


@app.cli.command("check-orders")
def check_orders() -> None:
    for (order_id,) in database().execute("SELECT id FROM orders WHERE state = 'waiting'"):
        try:
            on_result(satim.confirm(order_id))
        except SatimError as error:
            print(f"{order_id}: {error}")
