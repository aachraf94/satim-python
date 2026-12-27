"""What the FastAPI and Flask routes share: read the answer, write the page. No framework here."""

from dataclasses import dataclass
from html import escape
from typing import cast, get_args
from urllib.parse import urlencode

from satim._api import Language
from satim._texts import TEXTS
from satim.errors import SatimApiError, SatimError
from satim.models import Payment
from satim.receipts import Receipt

NO_STORE = {"Cache-Control": "no-store"}
UNKNOWN_ORDER = "6"

_STYLE = """
body { max-width: 34rem; margin: 2rem auto; padding: 0 1rem; font: 1rem/1.6 system-ui, sans-serif; }
h1 { font-size: 1.6rem; } h2 { font-size: 1.1rem; }
.paid { color: #14753b; } .refused { color: #b3261e; }
dl div { display: flex; gap: 1rem; padding: .5rem 0; border-bottom: 1px solid #d5d8dc; }
dt { flex: 0 0 45%; font-weight: 600; } dd { margin: 0; overflow-wrap: anywhere; }
button, .button { font: inherit; padding: .5rem 1rem; border: 1px solid #1d4f91;
  border-radius: .4rem; background: #1d4f91; color: #fff; text-decoration: none; cursor: pointer; }
.help { margin-top: 1.5rem; color: #4a5056; }
@media print { .actions { display: none; } }
"""


@dataclass(frozen=True, slots=True)
class Page:
    status: int
    html: str


def language_named(name: str | None, default: Language) -> Language:
    """SATIM adds `lang` to the return address, and anyone can change it."""
    name = (name or "").lower()
    return cast(Language, name) if name in get_args(Language) else default


def is_unknown(error: SatimError) -> bool:
    return isinstance(error, SatimApiError) and error.code == UNKNOWN_ORDER


def is_finished(payment: Payment) -> bool:
    return payment.is_paid or payment.is_refused or payment.is_refunded


def has_receipt(payment: Payment) -> bool:
    return payment.is_paid or payment.is_refunded


def receipt_of(
    payment: Payment, details: Payment | None, *, merchant: str, language: Language
) -> Receipt:
    """`details` is the answer of `status()`: the only one with the date of the payment. Without
    it the receipt has no date: today's would be wrong when the customer opens it again later."""
    paid_at = details.paid_at if details else None
    return Receipt.of(payment, merchant=merchant, paid_at=paid_at, language=language)


def result_page(payment: Payment, receipt: Receipt | None, *, language: Language) -> Page:
    texts = TEXTS[language]
    # Relative, so it stays right behind a proxy.
    pdf_url = "receipt.pdf?" + urlencode({"orderId": payment.order_id, "lang": language})
    if receipt is not None:
        rows = "".join(
            f"<div><dt>{escape(label)}</dt><dd><bdi>{escape(value)}</bdi></dd></div>"
            for label, value in receipt.rows
        )
        message = f"<p>{escape(receipt.message)}</p>" if receipt.message else ""
        body = (
            f'<h1 class="paid">{escape(texts.paid)}</h1>{message}'
            f"<h2>{escape(receipt.title)}</h2><dl>{rows}</dl>"
            f'<p class="actions"><button type="button" onclick="print()">{escape(texts.print)}'
            f'</button> <a class="button" href="{escape(pdf_url)}">{escape(texts.download)}</a></p>'
        )
        return Page(200, _html(texts.paid, body, language))
    if payment.is_refused:
        why = (
            texts.refused_text
            if payment.needs_refused_text
            else payment.message or texts.refused_text
        )
        body = (
            f'<h1 class="refused">{escape(texts.refused)}</h1>'
            f"<p>{escape(why)}</p>"
            f"<p>{escape(texts.order_number)}: <bdi>{escape(payment.order_number or '')}</bdi></p>"
        )
        return Page(200, _html(texts.refused, body, language))
    return waiting_page(language)


def waiting_page(language: Language, *, status: int = 200) -> Page:
    """SATIM did not answer clearly, or the shop failed. The page asks again by itself."""
    texts = TEXTS[language]
    body = f"<h1>{escape(texts.pending)}</h1><p>{escape(texts.pending_text)}</p>"
    refresh = '<meta http-equiv="refresh" content="10">'
    return Page(status, _html(texts.pending, body, language, head=refresh))


def _html(title: str, body: str, language: Language, *, head: str = "") -> str:
    direction = "rtl" if language == "ar" else "ltr"
    return (
        f'<!doctype html>\n<html lang="{language}" dir="{direction}">\n<head>\n'
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta name="robots" content="noindex">\n{head}'
        f"<title>{escape(title)}</title>\n<style>{_STYLE}</style>\n</head>\n<body>\n"
        f'<main>{body}<p class="help">{escape(TEXTS[language].help)}</p></main>\n</body>\n</html>\n'
    )
