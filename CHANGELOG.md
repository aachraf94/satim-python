# Changelog

This file follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed

- Django: on the checkout page, the customer accepts the general terms of online payment and the terms of sale. `{% satim_checkout %}` takes an optional `payment_terms_url` for the new link (#33).

### Fixed

- Django: a refund that would leave less than 50 DZD behind is refused before it happens, in `Payment.refund()` and in the admin refund form, since SATIM could never refund that remainder (#14).
- `register()` now sends `return_url` as `failUrl` when no `fail_url` is given (#34).

## [0.1.2] - 2026-12-27

Changes made by contributors. Still alpha, tested on the fake server only.

### Added

- `satim.new_order_number()` generates a 10-character order number without Django (#22).

### Fixed

- PDF receipts preserve Tamazight letters, including additional Latin letters and Tifinagh, using small SIL OFL licensed fallback fonts (#13, #17).
- PDF receipts NFC-normalize text so decomposed Tamazight letters stay readable (#18).
- The refused page no longer shows SATIM's text when it can say "accepted" (`OrderStatus` 3 with `respCode` 00), but our own sentence (#35).

## [0.1.1] - 2026-12-26

Fixes from a full review of the code. Still alpha, tested on the fake server only.

### Fixed

- A paid order is no longer read as refused when SATIM answers with error code 2 for "already confirmed": `confirm()` then reads the status of the order too.
- Django: a payment that SATIM took, but with another amount or an unclear answer, is no longer marked as expired after an hour. The customer is not told to pay again, and the problem stays visible in the admin.
- Django: "refunded" with the full amount still there is a problem to look at. It no longer delivers the order.
- Django: a text of SATIM that is too long for the database no longer stops a payment from being saved.
- Django: `satim_reconcile --every` goes on after a cut of the database.
- Django: `Payment.objects.start()` checks everything before it saves, and too long data is a `SatimValidationError`.
- FastAPI and Flask: the receipt has no date if SATIM does not give it, instead of the date of the day.
- A date that SATIM sends in another format no longer hides the result of the payment.
- A wrong port in `base_url` is a `SatimValidationError`.

### Changed

- If your own code fails when the customer comes back, they read that the payment is being checked and not to pay twice, instead of a bare error page. The status is still 500.
- Django: `check --deploy` warns when the shop still uses SATIM's test server.
- Django: checking many payments in the admin stops as soon as SATIM does not answer.

## [0.1.0] - 2026-12-26

First release. Alpha: tested on the fake server only, never on the real gateway.

### Added

- Guides for Django, FastAPI and Flask, and the fake server; `CONTRIBUTING.md`.
- Ready-made routes for FastAPI (`satim.fastapi`, extra `fastapi`) and Flask (`satim.flask`, extra `flask`): return page, receipt and PDF.
- Demo shop in `demo/`: a small Django cinema in Arabic, French and English, running on the fake server, with a Docker image.
- Django app (`satim.django`, extra `django`): payment and refund models, signals sent once, result page, checkout tag, admin with refunds, and the `satim_reconcile` command. For Django 5.2 to 6.1.
- Payment receipt (`satim.receipts`, extra `pdf`) in Arabic, French and English, with a PDF.
- `Payment.paid_at`: when the customer paid, if SATIM gives it.
- Core client, sync (`SatimClient`) and async (`AsyncSatimClient`): register, confirm, status and refund, with amounts in dinars and typed answers and errors.
- Fake SATIM server, from the command line (`python -m satim.fake`) or inside tests (`satim.fake.FakeSatim`): accepted, refused, abandoned and never confirmed payments.
- `examples/quickstart.py`: a payment from start to end without a SATIM account.
- Project setup: packaging, tests, linting and continuous integration.

[Unreleased]: https://github.com/aachraf94/satim-python/compare/v0.1.2...HEAD
[0.1.2]: https://github.com/aachraf94/satim-python/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/aachraf94/satim-python/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/aachraf94/satim-python/releases/tag/v0.1.0
