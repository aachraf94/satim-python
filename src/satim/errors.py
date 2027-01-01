"""Everything this package can raise. Catch `SatimError` to catch them all."""


class SatimError(Exception):
    """Base class of all the errors of this package."""


class SatimValidationError(SatimError, ValueError):
    """The data is wrong. Nothing was sent to SATIM."""


class SatimConnectionError(SatimError):
    """SATIM did not answer: no network, timeout, connection cut.

    The call may still have reached SATIM. Before you repeat a refund, check the
    payment with `status()`, or the customer could be refunded twice.
    """


class SatimResponseError(SatimError):
    """SATIM answered something we cannot read: an HTTP error, a web page, a missing field.

    As with `SatimConnectionError`, the call may have been carried out.
    """


class SatimApiError(SatimError):
    """SATIM understood the call and refused it.

    A refused card is not an error: `confirm()` returns it as a normal result.
    """

    def __init__(self, operation: str, code: str, message: str | None = None) -> None:
        self.operation = operation
        self.code = code
        self.message = message
        text = f"SATIM refused the {operation} call (code {code})"
        if message:
            text += f": {message}"
        hint = _HINTS.get((operation, code)) or _HINTS.get(("*", code))
        if hint:
            text += f" [{hint}]"
        super().__init__(text)


# From the public error tables. One code covers several cases, so these are only hints.
_HINTS = {
    ("register", "1"): "probably an order number already used: send a new one for each attempt",
    ("register", "3"): "unknown currency",
    ("register", "4"): "a required field is missing",
    ("register", "14"): "invalid payment way",
    ("refund", "5"): "wrong login or password, or invalid amount",
    ("refund", "7"): "system error, or the payment cannot be refunded in its current state",
    ("status", "5"): "this account may not read a status: see `endpoints`. Or wrong password",
    ("*", "5"): "wrong login or password, password to change, or invalid parameter",
    ("*", "6"): "SATIM does not know this order id",
    ("*", "7"): "system error on SATIM's side",
}
