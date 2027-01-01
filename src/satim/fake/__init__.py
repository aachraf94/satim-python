"""A fake SATIM server, to try and test payments without a merchant account (unofficial).

Run it with `python -m satim.fake`, or start it inside a test:

    with FakeSatim() as fake, SatimClient(**fake.settings) as satim:
        order = satim.register(order_number="A1", amount=1500, return_url="http://shop.test/")
        fake.pay(order.order_id)
        assert satim.confirm(order.order_id).is_paid

It follows public documentation, not a real SATIM account: passing here does not mean that
SATIM will accept your app.
"""

import re
import sys
import threading
import time
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from functools import partial
from http import HTTPStatus
from json import dumps
from socketserver import ThreadingMixIn
from types import TracebackType
from typing import Self, TypedDict
from urllib.parse import parse_qsl
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer
from wsgiref.types import StartResponse, WSGIEnvironment
from wsgiref.util import application_uri

from satim.fake._answers import FakeApi
from satim.fake._orders import ACCEPTED, OrderBook, Refusal
from satim.fake._pages import home_page, message_page, payment_page, reason_named
from satim.models import OrderStatus

__all__ = ["FakeSatim", "Refusal", "Settings"]

_API = "/payment/rest"
_PAYMENT_PAGE = "/payment/page"
_MAX_BODY = 64 * 1024


class Settings(TypedDict):
    """What `SatimClient` needs to talk to the fake server."""

    username: str
    password: str
    terminal_id: str
    base_url: str


@dataclass(frozen=True, slots=True)
class _Response:
    status: HTTPStatus
    body: str = ""
    content_type: str = "text/html; charset=utf-8"
    location: str | None = None


class FakeSatim:
    """The fake server. It is also a WSGI app, so any Python web server can run it.

    Orders stay in memory. After `timeout` seconds, an order nobody paid expires, and a payment
    the shop did not confirm is cancelled. SATIM does this too, but its delay is not public:
    20 minutes is the default of the platform behind it.
    """

    def __init__(
        self,
        *,
        username: str = "fake",
        password: str = "fake",  # noqa: S107 - not a secret
        terminal_id: str = "E000000001",
        timeout: float = 20 * 60,
        host: str = "127.0.0.1",
        port: int = 0,
        refused_calls: Collection[str] = (),
        clock: Callable[[], float] = time.time,
    ) -> None:
        """`port=0` takes any free port. `refused_calls` are calls that this account may not use,
        such as `/getOrderStatusExtended.do`: they answer "Access denied"."""
        self._book = OrderBook(timeout=timeout, clock=clock)
        self._api = FakeApi(
            book=self._book,
            username=username,
            password=password,
            terminal_id=terminal_id,
            refused_calls=refused_calls,
        )
        self._credentials = (username, password, terminal_id)
        self._address = (host, port)
        self._server: _Server | None = None

    # What the customer does

    def pay(self, order_id: str) -> str:
        """Accept the payment. Returns the address where the customer goes back to the shop."""
        return self._book.finish(order_id, OrderStatus.PAID, ACCEPTED).return_address

    def refuse(self, order_id: str, reason: Refusal = Refusal.INSUFFICIENT_FUNDS) -> str:
        """Refuse the payment. Returns the address where the customer goes back to the shop."""
        return self._book.finish(order_id, OrderStatus.DECLINED, reason.value).return_address

    def expire(self, order_id: str) -> None:
        """Skip the wait: an unpaid order expires, a payment nobody confirmed is cancelled."""
        self._book.expire(order_id)

    # Running the server

    @property
    def url(self) -> str:
        if self._server is None:
            raise RuntimeError("the fake server is not running: use `with FakeSatim() as fake:`")
        return f"http://{self._address[0]}:{self._server.server_port}"

    @property
    def settings(self) -> Settings:
        """Pass them to the client: `SatimClient(**fake.settings)`."""
        return self._settings(self.url)

    def start(self) -> Self:
        """Listen in the background, until `stop()`."""
        self._listen()
        # `stop()` waits for the next poll: a short one keeps the tests of our users fast.
        serve = partial(self._running.serve_forever, poll_interval=0.01)
        threading.Thread(target=serve, daemon=True).start()
        return self

    def stop(self) -> None:
        self._running.shutdown()
        self._running.server_close()
        self._server = None

    def serve_forever(self) -> None:
        """Listen, print how to connect and block until Ctrl+C."""
        self._listen(log=True)
        print(f"Fake SATIM server on {self.url} (Ctrl+C to stop)\n")
        for name, value in self.settings.items():
            print(f"  {name:<12} {value}")
        print("\nFor tests only: no bank, no card, no money.\n", flush=True)
        try:
            self._running.serve_forever()
        except KeyboardInterrupt:
            print("Stopped.")
        finally:
            self._running.server_close()
            self._server = None

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.stop()

    def _listen(self, *, log: bool = False) -> None:
        if self._server is not None:
            raise RuntimeError("the fake server is already running")
        self._server = _Server(self._address, _LoggingHandler if log else _QuietHandler)
        self._server.set_app(self)

    @property
    def _running(self) -> "_Server":
        if self._server is None:
            raise RuntimeError("the fake server is not running")
        return self._server

    def _settings(self, url: str) -> Settings:
        username, password, terminal_id = self._credentials
        return Settings(
            username=username,
            password=password,
            terminal_id=terminal_id,
            base_url=url.rstrip("/") + _API,
        )

    # Answering requests

    def __call__(self, environ: WSGIEnvironment, start_response: StartResponse) -> Iterable[bytes]:
        response = self._respond(environ)
        body = response.body.encode()
        headers = [
            ("Content-Type", response.content_type),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
        ]
        if response.location is not None:
            headers.append(("Location", response.location))
        start_response(f"{response.status.value} {response.status.phrase}", headers)
        return [body]

    def _respond(self, environ: WSGIEnvironment) -> _Response:
        method = environ["REQUEST_METHOD"]
        if method not in ("GET", "POST"):
            return _message(HTTPStatus.METHOD_NOT_ALLOWED, "Use GET or POST")
        path = environ.get("PATH_INFO") or "/"
        root = application_uri(environ).rstrip("/")
        length = environ.get("CONTENT_LENGTH") or "0"
        if not re.fullmatch(r"[0-9]{1,10}", length):
            return _message(HTTPStatus.BAD_REQUEST, "Wrong Content-Length")
        size = int(length)
        if size > _MAX_BODY:
            return _message(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Request too large")
        text = environ["wsgi.input"].read(size).decode(errors="replace") if method == "POST" else ""
        fields = dict(parse_qsl(environ.get("QUERY_STRING", "")) + parse_qsl(text))

        if path.startswith(f"{_API}/"):
            answer = self._api.answer(path.removeprefix(_API), fields, root + _PAYMENT_PAGE)
            if answer is None:
                return _message(HTTPStatus.NOT_FOUND, "Unknown call")
            return _Response(HTTPStatus.OK, dumps(answer), "application/json; charset=utf-8")
        if path == _PAYMENT_PAGE:
            return self._payment_page(fields, root, submitted=method == "POST")
        if path == "/":
            settings = {name: str(value) for name, value in self._settings(root).items()}
            page = home_page(settings, self._book.all(), root + _PAYMENT_PAGE)
            return _Response(HTTPStatus.OK, page)
        return _message(HTTPStatus.NOT_FOUND, "Page not found")

    def _payment_page(self, fields: dict[str, str], root: str, *, submitted: bool) -> _Response:
        order = self._book.find(fields.get("mdOrder", ""))
        if order is None:
            return _message(HTTPStatus.NOT_FOUND, "Unknown order")
        if not order.is_open:
            return _message(HTTPStatus.CONFLICT, "This order is already finished")
        if not submitted:
            return _Response(HTTPStatus.OK, payment_page(order, root + _PAYMENT_PAGE))

        minutes = f"{self._book.timeout / 60:g} minutes"
        try:
            match fields.get("action"):
                case "pay":
                    return _redirect(self.pay(order.order_id))
                case "refuse":
                    reason = reason_named(fields.get("reason", "")) or Refusal.INSUFFICIENT_FUNDS
                    return _redirect(self.refuse(order.order_id, reason))
                case "pay_and_leave":
                    self.pay(order.order_id)
                    text = (
                        "The money was taken, but the shop does not know. "
                        f"If it does not confirm within {minutes}, the payment is cancelled."
                    )
                    return _message(HTTPStatus.OK, "Paid, and the page is closed", text)
                case "leave":
                    text = f"The order stays unpaid and expires {minutes} after its creation."
                    return _message(HTTPStatus.OK, "The customer left without paying", text)
        except ValueError:  # finished in another tab in the meantime
            return _message(HTTPStatus.CONFLICT, "This order is already finished")
        return _message(HTTPStatus.BAD_REQUEST, "Unknown action")


def _message(status: HTTPStatus, title: str, text: str = "") -> _Response:
    return _Response(status, message_page(title, text))


def _redirect(url: str) -> _Response:
    return _Response(HTTPStatus.SEE_OTHER, location=url)


class _Server(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    request_queue_size = 128  # the default, 5, makes parallel tests wait
    # On Windows this option would let two servers share one port without any error.
    allow_reuse_address = sys.platform != "win32"


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


class _LoggingHandler(WSGIRequestHandler):
    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        # Without the query string: a GET call has the password in it.
        status = code.value if isinstance(code, HTTPStatus) else code
        path = getattr(self, "path", "").partition("?")[0]
        print(f"{self.command} {path} {status}", file=sys.stderr)
