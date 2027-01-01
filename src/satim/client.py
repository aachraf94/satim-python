"""The clients to use in your app: `SatimClient` and its async twin `AsyncSatimClient`."""

from collections.abc import Mapping
from decimal import Decimal
from types import TracebackType
from typing import Self, TypeVar

import httpx

from satim._api import CERTIFICATION_URL, Api, Call, Endpoints, Language, is_ambiguous
from satim.errors import SatimApiError, SatimConnectionError
from satim.models import Payment, RegisteredOrder

TIMEOUT = 30.0
T = TypeVar("T")


class SatimClient:
    """Talks to SATIM for one merchant and one terminal.

    Create it once and share it between threads. By default it uses SATIM's certification
    server: pass `base_url` for the fake server or for production.
    """

    def __init__(
        self,
        *,
        username: str,
        password: str,
        terminal_id: str,
        base_url: str = CERTIFICATION_URL,
        endpoints: Endpoints | None = None,
        language: Language = "fr",
        http_client: httpx.Client | None = None,
    ) -> None:
        """`http_client` is for your own proxy or timeout settings. You then close it yourself."""
        self._api = Api(
            username=username,
            password=password,
            terminal_id=terminal_id,
            base_url=base_url,
            endpoints=endpoints,
            language=language,
        )
        self._owns_http = http_client is None
        self._http = http_client or httpx.Client(timeout=TIMEOUT)

    def register(
        self,
        *,
        order_number: str,
        amount: Decimal | int,
        return_url: str,
        fail_url: str | None = None,
        description: str | None = None,
        language: Language | None = None,
        udf1: str | None = None,
        extra_params: Mapping[str, str] | None = None,
    ) -> RegisteredOrder:
        """Create an order. Save its `order_id`, then send the customer to its `form_url`.

        `amount` is in dinars. `order_number` has at most 10 letters or digits and is used only
        once: take a new one when the customer tries again. `udf1` is your own reference (by
        default the order number) and `extra_params` holds the others, such as `udf2`.
        """
        return self._send(
            self._api.register(
                order_number=order_number,
                amount=amount,
                return_url=return_url,
                fail_url=fail_url,
                description=description,
                language=language,
                udf1=udf1,
                extra_params=extra_params,
            )
        )

    def confirm(self, order_id: str, *, language: Language | None = None) -> Payment:
        """Ask for the result and tell SATIM that you have it.

        Call it when the customer comes back, and later for those who never do: SATIM cancels
        a payment that nobody confirms. `payment.message` is in `language`: pass the one the
        order was registered with, or the customer sees two languages.

        If the answer may only mean "already confirmed", it also calls `status()`. An account
        that cannot read a status gets a `SatimApiError`: the payment may still be accepted.
        """
        payment = self._send(self._api.confirm(order_id, language=language))
        if not is_ambiguous(payment):
            return payment
        try:
            return self.status(order_id, language=language)
        except SatimApiError as error:
            other_call = self._api.other_status(error, order_id, language=language)
            if other_call is None:
                raise
        return self._send(other_call)

    def status(self, order_id: str, *, language: Language | None = None) -> Payment:
        """Read an order without confirming it. It does not stop SATIM from cancelling it."""
        return self._send(self._api.status(order_id, language=language))

    def refund(self, order_id: str, amount: Decimal | int) -> None:
        """Give back `amount` dinars, all of the payment or a part. It returns nothing: an error
        is raised if SATIM refuses."""
        self._send(self._api.refund(order_id, amount))

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"SatimClient(username={self._api.username!r}, base_url={self._api.base_url!r})"

    def _send(self, call: Call[T]) -> T:
        try:
            response = self._http.post(call.url, data=call.data)
        except httpx.HTTPError as error:
            raise _connection_error(call, error) from error
        return call.read(response.status_code, response.content)


class AsyncSatimClient:
    """The same client for async code. See `SatimClient` for the details of each call."""

    def __init__(
        self,
        *,
        username: str,
        password: str,
        terminal_id: str,
        base_url: str = CERTIFICATION_URL,
        endpoints: Endpoints | None = None,
        language: Language = "fr",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api = Api(
            username=username,
            password=password,
            terminal_id=terminal_id,
            base_url=base_url,
            endpoints=endpoints,
            language=language,
        )
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=TIMEOUT)

    async def register(
        self,
        *,
        order_number: str,
        amount: Decimal | int,
        return_url: str,
        fail_url: str | None = None,
        description: str | None = None,
        language: Language | None = None,
        udf1: str | None = None,
        extra_params: Mapping[str, str] | None = None,
    ) -> RegisteredOrder:
        """See `SatimClient.register`."""
        return await self._send(
            self._api.register(
                order_number=order_number,
                amount=amount,
                return_url=return_url,
                fail_url=fail_url,
                description=description,
                language=language,
                udf1=udf1,
                extra_params=extra_params,
            )
        )

    async def confirm(self, order_id: str, *, language: Language | None = None) -> Payment:
        """See `SatimClient.confirm`."""
        payment = await self._send(self._api.confirm(order_id, language=language))
        if not is_ambiguous(payment):
            return payment
        try:
            return await self.status(order_id, language=language)
        except SatimApiError as error:
            other_call = self._api.other_status(error, order_id, language=language)
            if other_call is None:
                raise
        return await self._send(other_call)

    async def status(self, order_id: str, *, language: Language | None = None) -> Payment:
        """See `SatimClient.status`."""
        return await self._send(self._api.status(order_id, language=language))

    async def refund(self, order_id: str, amount: Decimal | int) -> None:
        """See `SatimClient.refund`."""
        await self._send(self._api.refund(order_id, amount))

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    def __repr__(self) -> str:
        return f"AsyncSatimClient(username={self._api.username!r}, base_url={self._api.base_url!r})"

    async def _send(self, call: Call[T]) -> T:
        try:
            response = await self._http.post(call.url, data=call.data)
        except httpx.HTTPError as error:
            raise _connection_error(call, error) from error
        return call.read(response.status_code, response.content)


def _connection_error(call: Call[T], error: httpx.HTTPError) -> SatimConnectionError:
    reason = str(error) or type(error).__name__
    return SatimConnectionError(f"{call.operation}: no answer from {call.url} ({reason})")
