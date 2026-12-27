"""Try a payment from start to end, without a SATIM account.

1. In a first terminal:   uv run python -m satim.fake
2. In a second terminal:  uv run python examples/quickstart.py
"""

from satim import SatimClient, SatimConnectionError, new_order_number

FAKE_SERVER = "http://127.0.0.1:8765"


def main() -> None:
    with SatimClient(
        username="fake",
        password="fake",  # noqa: S106 - the fake server's password
        terminal_id="E000000001",
        base_url=f"{FAKE_SERVER}/payment/rest",
    ) as satim:
        order = satim.register(
            order_number=new_order_number(),
            amount=1500,  # dinars
            return_url=f"{FAKE_SERVER}/",  # in a real app: your own return page
            description="Two tickets",
        )
        print(f"Open this page and choose how the payment ends:\n\n  {order.form_url}\n")

        while True:
            input("Then press Enter to ask SATIM for the result... ")
            payment = satim.confirm(order.order_id)
            if not payment.is_pending:
                break
            print("Not paid yet.")

        if payment.is_paid and payment.amount == 1500:
            print(f"Paid: {payment.amount} DZD, authorisation {payment.approval_code}")
            if input("Refund 500 DZD? [y/N] ").lower() == "y":
                satim.refund(order.order_id, 500)
                left = satim.confirm(order.order_id).deposited_amount
                print(f"Refunded. The shop keeps {left} DZD.")
        else:
            print(f"Not paid: {payment.message}")


if __name__ == "__main__":
    try:
        main()
    except SatimConnectionError as error:
        print(f"{error}\nStart the fake server first: uv run python -m satim.fake")
        raise SystemExit(1) from None
