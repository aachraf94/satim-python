import secrets

# Without the characters that people mix up: 0 and O, 1 and I.
ORDER_NUMBER_CHARACTERS = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def new_order_number() -> str:
    """Generate a random 10-character order number for one payment attempt.

    Keep a unique constraint in your database because random numbers can repeat.
    """
    return "".join(secrets.choice(ORDER_NUMBER_CHARACTERS) for _ in range(10))
