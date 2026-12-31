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

| Point | Finding |
|---|---|
| Confirm an order | `/confirmOrder.do` with `orderId` or `/public/acknowledgeTransaction.do` with `mdOrder`. Both addresses exist on `test2.satim.dz`. |
| Read a status | `/getOrderStatus.do` and `/getOrderStatusExtended.do` both exist on `test2.satim.dz`. |
| Production host | `cib.satim.dz`. `satim.dz` is SATIM's website, not the payment gateway. |
| Test host | `test2.satim.dz` is used for certification; `test.satim.dz` is used by already-certified merchants. |
| `fundingTypeIndicator` (bill payment) | Inside `jsonParams` (laravel-satim), or a separate field (satim-ts 1.1). |
| Amount with centimes | Accepted: `80650` (satim-ts); multiple of 100 only (satim-payment-module). |
| Status of a refused card | `6` (declined), according to satim-ts; `3` appears in other sources. |
| Error code `2` of a confirmation | The card was refused, according to three independent sources. |
The existence of an endpoint on the test gateway does not guarantee that it is enabled for every merchant. Confirm endpoint availability with SATIM before production use.

The certification checklist describes status `3` as "Rejected", while the status table describes it as "Reversed". The meaning should therefore be treated cautiously.

## What the fake server assumes

No public source answers these questions, so the fake server makes a choice. Do not rely on it.

| Question | Choice | Why |
|---|---|---|
| How long the customer has to pay | 20 minutes | Reported by GTS-MEGHNI/laravel-satim as the payment-page session timeout. |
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
- [GTS-MEGHNI/laravel-satim](https://github.com/GTS-MEGHNI/laravel-satim)
- [z3rco/satim-sdk](https://github.com/z3rco/satim-sdk)
- [satim-laravel](https://github.com/IdeaCraftersHQ/satim-laravel)
- [satim-ts production host report](https://github.com/bakissation/satim-ts/issues/17)
