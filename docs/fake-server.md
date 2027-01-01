# The fake SATIM server

SATIM gives test accounts to merchants only. This server answers like the public documentation says SATIM does, so you can build and test a shop first. It is a simulator: passing here does not mean that SATIM will accept your shop.

## From the command line

```bash
python -m satim.fake
```

It prints its address and the credentials to use. **Your shop can be in any language:** it is a normal HTTP server with SATIM's four calls.

| Call | Address |
|---|---|
| Register | `/payment/rest/register.do` |
| Confirm | `/payment/rest/public/acknowledgeTransaction.do` or `/payment/rest/confirmOrder.do` |
| Status | `/payment/rest/getOrderStatus.do` or `/payment/rest/getOrderStatusExtended.do` |
| Refund | `/payment/rest/refund.do` |

On the payment page you choose the end:

- **Pay**: the customer comes back, and the shop has to confirm.
- **Refuse**, with a reason: balance, expired card, wrong password and others.
- **Pay, then close the page**: the money is taken but nobody tells the shop. A shop that only trusts its return page loses this order.
- **Leave without paying**: the order expires.

An order that is paid but never confirmed is cancelled after 20 minutes. SATIM does this too, but its delay is not public. Choose another one with `--timeout`, in seconds; `--help` lists the options.

## In your tests

```python
from satim import SatimClient, new_order_number
from satim.fake import FakeSatim, Refusal

with FakeSatim() as fake, SatimClient(**fake.settings) as satim:
    order = satim.register(
        order_number=new_order_number(), amount=1500, return_url="https://shop.dz/return"
    )
    back = fake.refuse(order.order_id, Refusal.EXPIRED_CARD)
    assert satim.confirm(order.order_id).is_refused
```

- `fake.pay(order_id)`, `fake.refuse(order_id, reason)` and `fake.expire(order_id)` do what the customer would do. The first two return the address where the customer comes back.
- `fake.settings` is what `SatimClient` and `AsyncSatimClient` need.
- `FakeSatim(refused_calls=["/getOrderStatusExtended.do"])` answers "Access denied" to these calls, like an account that may not read a status.
- Each server has its own free port and its own orders, so tests can run in parallel.

`FakeSatim()` is also a WSGI application. Your tests can use it without any network:

```python
import httpx

fake = FakeSatim(username="fake", password="fake")
satim = SatimClient(
    username="fake",
    password="fake",
    terminal_id="E000000001",
    base_url="http://satim.test/payment/rest",
    http_client=httpx.Client(transport=httpx.WSGITransport(app=fake)),
)
```

For Django, see [the Django guide](django.md#test).

What the server copies, and what nobody could check, is in [satim-api.md](satim-api.md).
