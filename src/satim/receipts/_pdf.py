"""Draws the receipt. The font has French and Arabic letters, HarfBuzz joins the Arabic ones."""

import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING

# fpdf2 needs it for Arabic: without it, fail here with a clear message
import uharfbuzz  # type: ignore[import-untyped]  # noqa: F401
from fpdf import FPDF, FontFace

from satim._texts import TEXTS

if TYPE_CHECKING:
    from satim.receipts import Receipt

_FONTS = Path(__file__).parent / "fonts"


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def render(receipt: "Receipt") -> bytes:
    texts = TEXTS[receipt.language]
    right_to_left = receipt.language == "ar"
    side = "RIGHT" if right_to_left else "LEFT"

    pdf = FPDF(format=(148, 210))  # A5, in millimetres
    pdf.set_title(_nfc(f"{receipt.title} {receipt.order_number}"))
    pdf.set_lang(receipt.language)
    pdf.add_font("Tajawal", "", _FONTS / "Tajawal-Regular.ttf")
    pdf.add_font("Tajawal", "B", _FONTS / "Tajawal-Bold.ttf")
    pdf.add_font("SatimTamazight", "", _FONTS / "SatimTamazight-Regular.ttf")
    pdf.set_fallback_fonts(["SatimTamazight"])
    pdf.set_text_shaping(True)
    pdf.add_page()

    pdf.set_font("Tajawal", "B", 18)
    pdf.multi_cell(0, 10, _nfc(receipt.title), align=side, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Tajawal", "", 11)
    if receipt.message:
        pdf.multi_cell(0, 7, _nfc(receipt.message), align=side, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    widths = (55, 45) if right_to_left else (45, 55)
    label_style = FontFace(emphasis="BOLD")
    with pdf.table(
        col_widths=widths,
        text_align=side,
        borders_layout="HORIZONTAL_LINES",
        first_row_as_headings=False,
        line_height=8,
    ) as table:
        for label, value in receipt.rows:
            row = table.row()
            cells = [(_nfc(label), label_style), (_nfc(value), None)]
            for text, style in reversed(cells) if right_to_left else cells:
                row.cell(text, style=style)

    pdf.ln(6)
    pdf.multi_cell(0, 7, _nfc(texts.help), align=side, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
