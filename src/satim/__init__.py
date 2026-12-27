"""Accept CIB and Edahabia card payments in Python through SATIM (unofficial)."""

from satim._api import (
    CERTIFICATION_URL,
    PRODUCTION_URL,
    STAGING_URL,
    Endpoints,
    Language,
)
from satim.client import AsyncSatimClient, SatimClient
from satim.errors import (
    SatimApiError,
    SatimConnectionError,
    SatimError,
    SatimResponseError,
    SatimValidationError,
)
from satim.models import OrderStatus, Payment, RegisteredOrder
from satim.orders import new_order_number

__version__ = "0.1.1"

__all__ = [
    "CERTIFICATION_URL",
    "PRODUCTION_URL",
    "STAGING_URL",
    "AsyncSatimClient",
    "Endpoints",
    "Language",
    "OrderStatus",
    "Payment",
    "RegisteredOrder",
    "SatimApiError",
    "SatimClient",
    "SatimConnectionError",
    "SatimError",
    "SatimResponseError",
    "SatimValidationError",
    "new_order_number",
]
