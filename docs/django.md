# Django

For Django 5.2, 6.0 and 6.1. It works on the databases that Django supports; use PostgreSQL, MySQL or another one with row locks if several processes serve your shop.

## Install

```bash
pip install "satim-python[django]"
```

```python
# settings.py
INSTALLED_APPS = [
    ...,
    "satim.django",
]

SATIM = {
    "USERNAME": os.environ["SATIM_USERNAME"],
    "PASSWORD": os.environ["SATIM_PASSWORD"],
    "TERMINAL_ID": os.environ["SATIM_TERMINAL_ID"],
    "MERCHANT_NAME": "Librairie El Kitab",
}
```

```python
# urls.py
urlpatterns = [
    ...,
    path("payments/", include("satim.django.urls")),
]
```

```bash
python manage.py migrate
python manage.py check  # and once online: python manage.py check --deploy
```

Without a SATIM account, run `python -m satim.fake` in another terminal and use the settings it prints.

![The receipt in Arabic, on a phone](images/receipt-ar.png)

## Start a payment

```python
from django.shortcuts import get_object_or_404, redirect, render

from satim import SatimError
from satim.django.forms import CheckoutForm
from satim.django.models import Payment


def checkout(request, pk):
    order = get_object_or_404(Order, pk=pk, customer=request.user, is_paid=False)
    form = CheckoutForm(request.POST or None)
    if form.is_valid():
        try:
            payment = Payment.objects.start(
                request=request,
                amount=order.total,  # dinars, as int or Decimal
                reference=str(order.pk),
                next_url=order.get_absolute_url(),
            )
        except SatimError:
            form.add_error(None, "Payment is not available right now.")
        else:
            return redirect(payment.form_url)
    return render(request, "checkout.html", {"order": order, "form": form})
```

```html
{% load satim %}
{% satim_checkout form order.total terms_url="/terms/" payment_terms_url="/payment-terms/" %}
```

The tag shows what SATIM wants on this page: the total, the terms to accept, the button and the toll-free number. The customer accepts two texts, the general terms of online payment (`payment_terms_url`) and your terms of sale (`terms_url`). Each link appears only if you give its address. **SATIM also wants a captcha**, which you choose. With [django-simple-captcha](https://github.com/mbi/django-simple-captcha):

```python
class MyCheckoutForm(CheckoutForm):
    captcha = CaptchaField()
```

A customer who fails and tries again gets a new `Payment` with the same `reference`.

## Deliver

SATIM sends the customer back to a page of this app. It asks SATIM for the result, then shows the receipt (print, PDF, e-mail) or the reason of the refusal, in Arabic, French or English. Your shop hears about it through a signal:

```python
from django.dispatch import receiver

from satim.django.signals import payment_paid


@receiver(payment_paid)
def deliver(payment, **kwargs):
    Order.objects.filter(pk=payment.reference).update(is_paid=True)
```

| Signal | When |
|---|---|
| `payment_paid` | The money was taken. Deliver. |
| `payment_failed` | Refused or expired. The customer may try again. |
| `payment_refunded` | Some or all of the money went back: `payment.refunded_amount`. |

- **Each change is sent once**, even if the customer opens the page ten times while the command below runs.
- **Your database work is saved with the payment or not at all.** If your code raises, the payment stays unfinished and is tried again.
- **For e-mails, tasks and other services**, use `transaction.on_commit()`: they cannot be undone.
- A payment can be paid after `payment_failed`, if SATIM says so later. `payment_paid` has the last word.
- **The same order can be paid twice**, by a customer with two tabs open. If your order is already paid when `payment_paid` arrives, give this second payment back with `payment.refund()`, outside the receiver.
- If your receiver fails, the customer reads that the payment is being checked. The error is in the `satim` log and the page has the status 500.

Connect the receivers in the `ready()` method of your app, [as usual](https://docs.djangoproject.com/en/stable/topics/signals/#connecting-receiver-functions).

## The customers who never come back

Some customers pay and close the page. SATIM does not call your shop, and it cancels a payment that nobody confirms. So run this all the time, next to your web server:

```bash
python manage.py satim_reconcile --every 60
```

Or without `--every`, from cron. A payment that stays unpaid for `EXPIRE_AFTER` seconds is marked as expired, and this command does not look at it again. Keep this delay longer than the time SATIM gives the customer to pay.

If SATIM took the money but its answer does not match your payment, such as another amount, the payment stays unfinished with a **problem**. The admin has a filter for them: look at each one.

## Refund

In the admin, open a payment, then **Check or refund**. It needs the permission `satim.refund_payment`. In code:

```python
payment.refund(500)  # or payment.refund() for all that is left
```

A refund that would leave less than 50 DZD raises `RefundError`, because the package cannot refund less than 50 DZD later. The message says how much you can refund.

The refund is saved before SATIM is called. If the answer is lost, nobody knows whether the money went back: the refund stays "sent" and blocks the next ones, so that nobody is refunded twice. **Check with SATIM** often settles it. If not, look at your account on SATIM's site and tell the admin whether it was done.

`refund()` cannot run inside `transaction.atomic()`, or with `ATOMIC_REQUESTS` in your own views (use `transaction.non_atomic_requests`): the trace of the refund must survive an error.

## Settings

| `SATIM[...]` | Default | |
|---|---|---|
| `USERNAME`, `PASSWORD`, `TERMINAL_ID` | | From SATIM. |
| `BASE_URL` | `satim.CERTIFICATION_URL` | For real payments, `satim.PRODUCTION_URL`. |
| `ENDPOINTS` | `{}` | Other addresses, such as `{"confirm": "/confirmOrder.do"}`. |
| `MERCHANT_NAME` | `""` | Your name on the receipt. |
| `LANGUAGE` | `"fr"` | When the page is not in Arabic, French or English. |
| `EXPIRE_AFTER` | `3600` | Seconds. |
| `SITE_URL` | `""` | `"https://shop.dz"`, only to start a payment without a request. |
| `CLIENT` | `None` | A function that returns your own `SatimClient`, for a proxy for example. |

## Change the pages

Put your own `satim/base.html` in your templates, with the blocks `extra_head`, `title` and `content`, and place your app before `satim.django` in `INSTALLED_APPS`. The CSS classes start with `satim`. `satim/result.html` and `satim/checkout.html` can be replaced the same way.

If your shop is behind a proxy, set `SECURE_PROXY_SSL_HEADER` and `ALLOWED_HOSTS`: the return address is built from the request.

## Test

```python
import pytest

from satim.django.models import Payment
from satim.fake import FakeSatim


@pytest.fixture
def fake(settings):
    with FakeSatim() as fake:
        options = {name.upper(): value for name, value in fake.settings.items()}
        settings.SATIM = {**options, "SITE_URL": "http://testserver"}
        yield fake


def test_delivery(fake, client, db):
    payment = Payment.objects.start(amount=1500, reference="42")
    client.get(fake.pay(payment.order_id))  # the customer pays and comes back
    payment.refresh_from_db()
    assert payment.was_paid
```
