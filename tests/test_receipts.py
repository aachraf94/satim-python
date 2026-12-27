import io
import sys
import unicodedata
from datetime import UTC, datetime
from decimal import Decimal
from typing import get_args

import pytest
from pypdf import PdfReader

from satim import Language, SatimClient
from satim._texts import TEXTS
from satim.fake import FakeSatim
from satim.receipts import Receipt, format_amount

NEW_YEAR = datetime(2026, 12, 31, 23, 30, tzinfo=UTC)


def receipt(language: Language = "fr", **changes: object) -> Receipt:
    data: dict[str, object] = {
        "merchant": "Librairie El Kitab",
        "order_id": "V721uPPfNNofVQAAABL3",
        "order_number": "CMD0000004",
        "amount": Decimal("1500.50"),
        "paid_at": NEW_YEAR,
        "approval_code": "913180",
        "message": TEXTS[language].paid,
        "masked_card": "6280****7215",
    }
    return Receipt(**(data | changes), language=language)  # type: ignore[arg-type]


def test_amounts_follow_the_language() -> None:
    assert format_amount(Decimal("1234567.5"), "fr").replace("\xa0", " ") == "1 234 567,50 DZD"
    assert format_amount(Decimal("1234567.5"), "en").replace("\xa0", " ") == "1,234,567.50 DZD"


def test_the_receipt_has_all_that_satim_asks_for() -> None:
    values = [value.replace("\xa0", " ") for _, value in receipt().rows]
    assert values == [
        "Librairie El Kitab",
        "CMD0000004",
        "V721uPPfNNofVQAAABL3",
        "913180",
        "01/01/2027 00:30",  # the time in Algiers
        "1 500,50 DZD",
        "CIB / Edahabia",
        "6280****7215",
    ]


def test_empty_lines_are_left_out() -> None:
    labels = [label for label, _ in receipt("en", approval_code=None, masked_card=None).rows]
    assert "Authorisation number" not in labels
    assert "Card" not in labels
    assert "Refunded" not in labels


@pytest.mark.parametrize("language", get_args(Language))
def test_pdf_in_each_language(language: Language) -> None:
    reader = PdfReader(io.BytesIO(receipt(language, refunded=Decimal(500)).pdf()))
    assert len(reader.pages) == 1
    text = reader.pages[0].extract_text()
    for value in ("CMD0000004", "V721uPPfNNofVQAAABL3", "913180", "3020"):
        assert value in text
    fonts = str(reader.pages[0]["/Resources"]["/Font"])  # type: ignore[index]
    assert fonts


def test_a_long_merchant_name_stays_on_the_page() -> None:
    reader = PdfReader(io.BytesIO(receipt(merchant="Librairie " * 20).pdf()))
    assert "3020" in reader.pages[0].extract_text()


def test_tamazight_letters_are_preserved_in_the_pdf() -> None:
    merchant = "Taẓrut n Ɣerdaya: ɛ č ǧ ḍ ḥ ṛ ṣ ṭ ẓ Ɛ Č Ǧ Ḍ Ḥ Ṛ Ṣ Ṭ Ẓ"
    reader = PdfReader(io.BytesIO(receipt(merchant=merchant).pdf()))

    extracted = "".join(reader.pages[0].extract_text().split())
    assert "".join(merchant.split()) in extracted


def test_decomposed_tamazight_letters_are_composed_in_the_pdf() -> None:
    merchant = unicodedata.normalize("NFD", "Taẓrut")
    reader = PdfReader(io.BytesIO(receipt(merchant=merchant).pdf()))

    extracted = reader.pages[0].extract_text()
    assert "\u1e93" in extracted
    assert "Taẓrut" in extracted


def test_without_the_pdf_extra_the_error_says_what_to_install(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delitem(sys.modules, "satim.receipts._pdf", raising=False)
    monkeypatch.setitem(sys.modules, "fpdf", None)
    with pytest.raises(ModuleNotFoundError, match=r"satim-python\[pdf\]"):
        receipt().pdf()


def test_an_unknown_date_is_left_out() -> None:
    assert len(receipt(paid_at=None).rows) == len(receipt().rows) - 1
    assert receipt(paid_at=None).pdf()


def test_a_date_without_time_zone_is_refused() -> None:
    with pytest.raises(ValueError, match="time zone"):
        receipt(paid_at=datetime(2026, 1, 1))


def test_receipt_of_a_payment() -> None:
    with FakeSatim() as fake, SatimClient(**fake.settings) as satim:
        order = satim.register(order_number="A1", amount=1500, return_url="http://shop.test/")
        with pytest.raises(ValueError, match="not paid"):
            Receipt.of(satim.confirm(order.order_id), merchant="Shop", paid_at=NEW_YEAR)
        fake.pay(order.order_id)
        paid = Receipt.of(satim.confirm(order.order_id), merchant="Shop", paid_at=NEW_YEAR)
        assert (paid.amount, paid.refunded, paid.paid_at) == (Decimal(1500), Decimal(0), NEW_YEAR)
        satim.refund(order.order_id, 500)
        refunded = Receipt.of(satim.confirm(order.order_id), merchant="Shop", paid_at=NEW_YEAR)
        assert refunded.refunded == Decimal(500)
