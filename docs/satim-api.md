# The SATIM API: what we know

SATIM gives its technical guide to merchants only. These notes come from public sources and **have not been tested against a real SATIM account**.

## Payment flow

1. The app registers an order with `register.do` and receives an `orderId` and a `formUrl`.
2. The customer pays on SATIM's page (`formUrl`).
3. SATIM sends the customer back to the app's `returnUrl` or `failUrl`.
4. The app asks SATIM for the result. The redirect alone proves nothing.

SATIM has no webhook, and an order that nobody confirms is cancelled after a timeout.

## Known rules

- Amounts are sent in centimes: 1 500 DZD is `150000`. The minimum is 50 DZD.
- The currency code is `012`.
- `orderNumber` has at most 10 characters and must be unique.
- `register()` always sends `failUrl`. It uses `return_url` when `fail_url` is omitted.
- `jsonParams` carries `force_terminal_id` and `udf1`, both required.
- `POST` keeps the credentials out of URLs and logs.
- `OrderStatus` `2` means paid.
- SATIM adds the order id to the return address: `?orderId=...&lang=fr`.
- Several refunds are possible, up to the amount paid.

## Still uncertain

Public packages do not agree on these points, so they must stay configurable.

| Point | Variant A | Variant B |
|---|---|---|
| Confirm an order | `/confirmOrder.do` with `orderId` (satim-php, onegate-dz) | `/public/acknowledgeTransaction.do` with `mdOrder` (satim-ts, laravel-satim) |
| Read a status | `/getOrderStatus.do` (satim-php) | `/getOrderStatusExtended.do` (laravel-satim) |
| Production host | `cib.satim.dz` (satim-php, laravel-satim, onegate-dz) | `satim.dz` (satim-ts) |
| Test host | `test2.satim.dz` (satim-ts, laravel-satim, onegate-dz) | `test.satim.dz` (satim-php) |
| `fundingTypeIndicator` (bill payment) | inside `jsonParams` (laravel-satim) | a field of its own (satim-ts 1.1) |
| Amount with centimes | accepted: `80650` (satim-ts) | multiple of 100 only (satim-payment-module) |
| Status of a refused card | `6`, declined (satim-ts) | `3` (satim-php and satim-ts's certification page) |
| Error code `2` of a confirmation | the card was refused (satim-ts) | the order was already confirmed ([Satim-Payment-Gateway-Integration](https://github.com/zakblacki/Satim-Payment-Gateway-Integration)) |

According to satim-ts, `test2` is for merchants going through certification and `test` is for merchants who are already certified.

By default this package uses variant B for the first two rows, `cib.satim.dz` and `test2.satim.dz`. When error code `2` comes without a refused status, `confirm()` also reads the status of the order to know which one it is. If SATIM denies `/getOrderStatusExtended.do` to the account, it tries `/getOrderStatus.do`. If that is denied too, it raises a `SatimApiError` and the payment stays unfinished, because it may have been accepted.

## What the fake server assumes

No public source answers these questions, so the fake server makes a choice. Do not rely on it.

| Question | Choice | Why |
|---|---|---|
| How long before SATIM cancels an order | 20 minutes, can be changed | default life of an order on the BPC platform, which SATIM seems to use |
| Status of a payment cancelled because nobody confirmed it | `3`, reversed | BPC calls it "authorization canceled" |
| Status of an order that expired unpaid | `6`, with action code `-2007` | satim-php reads `-2007` as expired |
| Status after a partial refund | `4`, and `depositAmount` goes down | BPC: each refund changes the deposited amount |
| Confirming the same order again | same answer as the first time | nothing found |
| Codes that explain a refusal | plausible values | SATIM's list is not public: show the message, do not act on the code |

## Checkout and receipt rules

Before going live, a merchant has to show, among other things:

- **Checkout page:** a clear final amount, accepted terms of sale, a captcha, the CIB logo and the SATIM number 3020.
- **Return page:** SATIM's message, the order numbers, the authorisation number, the date, the amount and the payment method.
- **Receipt:** print, PDF download and e-mail.

## Sources

- [satim-ts documentation](https://github.com/bakissation/satim-ts/tree/main/docs)
- [satim-php](https://github.com/PiteurStudio/satim-php)
- [laravel-satim](https://github.com/achetibi/laravel-satim)
- [onegate-dz](https://github.com/sabdo-cr7/onegate-dz)
- [satim-payment-module](https://github.com/kyoucef27/satim-payment-module)
- [BPC REST documentation](https://dev.bpcbt.com/en/integration/api/rest/rest.html)
- [tasdid](https://github.com/bakissation/tasdid)
- [Guiddini: SATIM page requirements](https://guiddini.dz/docs/api/satim-requirements)
- [CIBWEB portal, GIE Monétique](https://www.cibweb.dz/fr/)
