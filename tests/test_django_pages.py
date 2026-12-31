"""What the customer and the shop's staff see."""

import io
import re
from decimal import Decimal
from typing import Any

import pytest
from django import forms
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission, User
from django.core import mail
from django.core.checks import run_checks
from django.core.management import call_command
from django.template import Context, Template
from django.test import Client
from django.urls import reverse
from django.utils import translation
from pypdf import PdfReader
from pytest_django.fixtures import Settings

from satim import CERTIFICATION_URL, PRODUCTION_URL
from satim.django.forms import CheckoutForm
from satim.django.models import Payment, Refund
from satim.django.signals import payment_paid
from satim.fake import FakeSatim
from satim.fake._orders import Outcome
from satim.models import OrderStatus
from tests.conftest import Line
from tests.test_django_payments import REFUND_500, new_payment, paid_payment

State = Payment.State


@pytest.fixture
def browser() -> Client:
    return Client(enforce_csrf_checks=False)


def pay_and_come_back(browser: Client, fake: FakeSatim, payment: Payment) -> str:
    address = fake.pay(payment.order_id or "").removeprefix("http://testserver")
    return browser.get(address).content.decode()


# The customer


@pytest.mark.parametrize(
    ("language", "title", "message"),
    [
        ("fr", "Paiement accepté", "Votre paiement a été accepté"),
        ("en", "Payment accepted", "Your payment was accepted"),
        ("ar", "تم قبول الدفع", "تم قبول الدفع"),
    ],
)
def test_the_result_page_confirms_and_shows_the_receipt(
    shop: list[str], browser: Client, fake: FakeSatim, language: Any, title: str, message: str
) -> None:
    payment = new_payment(language=language, next_url="/orders/7/")
    page = pay_and_come_back(browser, fake, payment)
    payment.refresh_from_db()
    assert shop == ["paid"]
    assert f"<title>{title}</title>" in page
    assert message in page
    assert f'<html lang="{language}" dir="{"rtl" if language == "ar" else "ltr"}">' in page
    for text in (payment.order_id, payment.order_number, payment.approval_code, "3020"):
        assert str(text) in page
    for text in ("Librairie El Kitab", 'href="/orders/7/"', "receipt.pdf", "satim.js"):
        assert text in page
    assert "http-equiv" not in page


def test_opening_the_return_address_without_paying_proves_nothing(
    shop: list[str], browser: Client
) -> None:
    payment = new_payment()
    page = browser.get(payment.get_absolute_url() + f"?orderId={payment.order_id}&lang=fr")
    assert "Paiement en cours de vérification" in page.content.decode()
    assert 'http-equiv="refresh"' in page.content.decode()
    assert "no-store" in page["Cache-Control"]
    assert shop == []


def test_the_refused_page_shows_why(shop: list[str], browser: Client, fake: FakeSatim) -> None:
    payment = new_payment()
    fake.refuse(payment.order_id or "")
    page = browser.get(payment.get_absolute_url()).content.decode()
    assert "Paiement refusé" in page
    assert "Solde insuffisant" in page
    assert "3020" in page
    assert "receipt.pdf" not in page


def test_the_refused_page_ignores_satim_text_that_says_accepted(
    shop: list[str], browser: Client, fake: FakeSatim
) -> None:
    payment = new_payment()
    fake._book.finish(
        payment.order_id or "",
        OrderStatus.REVERSED,
        Outcome(
            "00",
            0,
            {
                "EN": "Your payment was accepted",
                "FR": "Votre paiement a été accepté",
                "AR": "تم قبول الدفع",
            },
        ),
    )
    page = browser.get(payment.get_absolute_url()).content.decode()
    assert "Paiement refusé" in page
    assert "Votre transaction a été rejetée." in page
    assert "Votre paiement a été accepté" not in page


def test_when_satim_is_down_the_customer_waits(
    shop: list[str], browser: Client, fake: FakeSatim, line: Line
) -> None:
    payment = new_payment()
    line.is_cut = True
    page = browser.get(payment.get_absolute_url())
    assert page.status_code == 200
    assert "Ne payez pas une deuxième fois" in page.content.decode()
    line.is_cut = False
    assert "Paiement accepté" in pay_and_come_back(browser, fake, payment)


def test_when_the_shop_fails_the_customer_waits(
    shop: list[str], browser: Client, fake: FakeSatim
) -> None:
    def broken(**kwargs: object) -> None:
        raise RuntimeError("the shop has a bug")

    payment = new_payment()
    payment_paid.connect(broken)
    try:
        page = browser.get(fake.pay(payment.order_id or ""))
    finally:
        payment_paid.disconnect(broken)
    assert page.status_code == 500
    assert "Ne payez pas une deuxième fois" in page.content.decode()
    assert "Paiement accepté" in browser.get(payment.get_absolute_url()).content.decode()


def test_satim_texts_are_escaped(shop: list[str], browser: Client, fake: FakeSatim) -> None:
    payment = paid_payment(fake)
    Payment.objects.update(message="<script>alert(1)</script>")
    page = browser.get(payment.get_absolute_url()).content.decode()
    assert "<script>alert" not in page
    assert "&lt;script&gt;alert" in page


def test_pdf(shop: list[str], browser: Client, fake: FakeSatim) -> None:
    payment = new_payment()
    address = reverse("satim:receipt-pdf", args=[payment.token])
    assert browser.get(address).status_code == 404
    pay_and_come_back(browser, fake, payment)
    answer = browser.get(address)
    assert answer["Content-Type"] == "application/pdf"
    assert f"receipt-{payment.order_number}.pdf" in answer["Content-Disposition"]
    text = PdfReader(io.BytesIO(answer.content)).pages[0].extract_text()
    assert payment.order_number in text


def test_email_with_a_limit(shop: list[str], browser: Client, fake: FakeSatim) -> None:
    payment = paid_payment(fake, language="en")
    address = reverse("satim:receipt-email", args=[payment.token])
    answer = browser.post(address, {"email": "client@example.com"}, follow=True)
    assert "The receipt was sent." in answer.content.decode()
    message = mail.outbox[0]
    assert message.to == ["client@example.com"]
    assert message.subject == f"Payment receipt {payment.order_number}"
    assert "1,500.00" in str(message.body)
    assert len(message.attachments) == 1

    wrong = {"email": "a@example.com\nBcc: b@example.com"}
    answer = browser.post(address, wrong, follow=True)
    assert "was not sent" in answer.content.decode()
    for _ in range(10):
        answer = browser.post(address, {"email": "client@example.com"}, follow=True)
    assert len(mail.outbox) == 5
    assert "<form" not in answer.content.decode()


def test_wrong_calls(shop: list[str], browser: Client) -> None:
    payment = new_payment()
    unknown = "00000000-0000-0000-0000-000000000000"
    assert browser.get(reverse("satim:result", args=[unknown])).status_code == 404
    assert browser.post(payment.get_absolute_url()).status_code == 405
    assert browser.get(reverse("satim:receipt-email", args=[payment.token])).status_code == 405
    answer = Client(enforce_csrf_checks=True).post(
        reverse("satim:receipt-email", args=[payment.token]), {"email": "a@example.com"}
    )
    assert answer.status_code == 403


# The checkout


class FormWithCaptcha(CheckoutForm):
    captcha = forms.CharField(label="2 + 2")


def test_checkout_tag() -> None:
    template = Template('{% load satim %}{% satim_checkout form 1500 terms_url="/terms/" %}')
    with translation.override("fr"):
        html = template.render(Context({"form": FormWithCaptcha(), "csrf_token": "secret-token"}))
    for text in ("1\xa0500,00\xa0DZD", "secret-token", 'href="/terms/"', "2 + 2", "3020"):
        assert text in html
    assert "accepte les conditions" in html


@pytest.mark.parametrize(
    ("language", "payment", "sale"),
    [
        ("ar", "الشروط العامة للدفع الإلكتروني", "الشروط العامة للبيع"),
        ("fr", "conditions générales de paiement en ligne", "conditions générales de vente"),
        ("en", "general terms of online payment", "terms of sale"),
    ],
)
def test_checkout_tag_names_and_links_both_terms(language: str, payment: str, sale: str) -> None:
    template = Template(
        "{% load satim %}"
        '{% satim_checkout form 1500 terms_url="/terms/" payment_terms_url="/payment-terms/" %}'
    )
    with translation.override(language):
        form = CheckoutForm()
        html = template.render(Context({"form": form}))
    label = str(form.fields["accept_terms"].label)
    assert payment in label
    assert sale in label
    links = dict(re.findall(r'<a href="([^"]+)"[^>]*>([^<]+)</a>', html))
    assert payment in links["/payment-terms/"]
    assert sale in links["/terms/"]


def test_checkout_tag_still_works_with_only_the_terms_of_sale() -> None:
    template = Template('{% load satim %}{% satim_checkout form 1500 "/terms/" %}')
    html = template.render(Context({"form": CheckoutForm()}))
    assert html.count("<a ") == 1
    assert 'href="/terms/"' in html


def test_the_terms_must_be_accepted() -> None:
    assert not CheckoutForm({}).is_valid()
    assert CheckoutForm({"accept_terms": "on"}).is_valid()


# The staff


def staff(*permissions: str) -> Client:
    user = User.objects.create_user("staff", is_staff=True)
    user.user_permissions.set(Permission.objects.filter(codename__in=permissions))
    client = Client()
    client.force_login(user)
    return client


def manage(payment: Payment) -> str:
    return reverse("admin:satim_payment_manage", args=[payment.pk])


def test_admin_pages(shop: list[str], fake: FakeSatim) -> None:
    client = staff("view_payment", "refund_payment")
    payment = paid_payment(fake, reference="order-42")
    payment.refund(500)
    page = client.get(reverse("admin:satim_payment_changelist"), {"q": "order-42"})
    assert payment.order_number in page.content.decode()
    page = client.get(reverse("admin:satim_payment_change", args=[payment.pk]))
    assert manage(payment) in page.content.decode()
    assert "Done" in page.content.decode()
    assert 'name="_save"' not in page.content.decode()
    assert str(payment.token) not in page.content.decode()
    page = client.get(manage(payment))
    assert "1000.00 at most" in page.content.decode()
    assert client.get(manage(payment).replace(str(payment.pk), "999999")).status_code == 404


def test_admin_problem_filter(shop: list[str]) -> None:
    client = staff("view_payment")
    good, bad = new_payment(), new_payment()
    Payment.objects.filter(pk=bad.pk).update(problem="strange answer")
    address = reverse("admin:satim_payment_changelist")
    for value, shown, hidden in (("yes", bad, good), ("no", good, bad)):
        page = client.get(address, {"problem": value}).content.decode()
        assert shown.order_number in page
        assert hidden.order_number not in page


def test_admin_check(shop: list[str], fake: FakeSatim, line: Line) -> None:
    client = staff("view_payment")
    payment = new_payment()
    fake.pay(payment.order_id or "")
    line.is_cut = True
    answer = client.post(manage(payment), {"action": "check"}, follow=True)
    assert "no network" in answer.content.decode()
    line.is_cut = False
    answer = client.post(
        reverse("admin:satim_payment_changelist"),
        {"action": "check_payments", "_selected_action": [payment.pk]},
        follow=True,
    )
    assert f"{payment}: Paid" in answer.content.decode()
    assert shop == ["paid"]


def test_admin_checks_many_until_satim_is_down(shop: list[str], line: Line) -> None:
    payments = [new_payment() for _ in range(3)]
    line.is_cut = True
    answer = staff("view_payment").post(
        reverse("admin:satim_payment_changelist"),
        {"action": "check_payments", "_selected_action": [payment.pk for payment in payments]},
        follow=True,
    )
    assert "the next payments were not checked" in answer.content.decode()
    assert Payment.objects.exclude(checked_at=None).count() == 1


def test_admin_refund(shop: list[str], fake: FakeSatim) -> None:
    client = staff("view_payment", "refund_payment")
    payment = paid_payment(fake)
    data = REFUND_500 | {"amount": "1500.01"}
    assert "Only 1500.00 DZD" in client.post(manage(payment), data).content.decode()
    client.post(manage(payment), REFUND_500)
    double_click = client.post(manage(payment), REFUND_500, follow=True)
    assert "in the meantime" in double_click.content.decode()
    payment.refresh_from_db()
    assert payment.refunded_amount == Decimal(500)
    refund = payment.refunds.get()
    assert refund.user == User.objects.get()
    assert "Refunded 500 DZD" in LogEntry.objects.get().change_message


def test_admin_settles_an_unclear_refund(shop: list[str], fake: FakeSatim, line: Line) -> None:
    client = staff("view_payment", "refund_payment")
    payment = paid_payment(fake)
    line.is_cut = True
    answer = client.post(manage(payment), REFUND_500, follow=True)
    page = answer.content.decode()
    assert "Check the payment before you try again" in page
    assert "The customer was not refunded" in page
    assert 'name="amount"' not in page
    client.post(manage(payment), {"action": "not_done"})
    refund = payment.refunds.get()
    assert refund.state == Refund.State.REFUSED
    assert refund.note == "Marked as not done by staff"


def test_admin_permissions(shop: list[str], fake: FakeSatim) -> None:
    payment = paid_payment(fake)
    client = staff("view_payment")
    page = client.get(manage(payment)).content.decode()
    assert "Refund the customer" not in page
    for action in ("refund", "done", "not_done"):
        answer = client.post(manage(payment), REFUND_500 | {"action": action})
        assert answer.status_code == 403
    assert not payment.refunds.exists()
    User.objects.all().delete()
    assert staff().get(manage(payment)).status_code == 403


# The settings


def test_checks(settings: Settings) -> None:
    def ids() -> set[str | None]:
        return {message.id for message in run_checks(include_deployment_checks=True)}

    settings.SATIM = {**settings.SATIM, "BASE_URL": PRODUCTION_URL}
    assert not any(str(name).startswith("satim") for name in ids())
    settings.SATIM = {**settings.SATIM, "BASE_URL": CERTIFICATION_URL}
    assert "satim.W003" in ids()
    settings.SATIM = {"USERNAME": "x", "LANGUAGE": "de", "PASWORD": "x", "BASE_URL": "http://x"}
    assert {"satim.E002", "satim.E003", "satim.E004", "satim.W001", "satim.W002"} <= ids()
    del settings.SATIM
    assert "satim.E001" in ids()


@pytest.mark.django_db
def test_the_migrations_are_up_to_date() -> None:
    call_command("makemigrations", check=True, dry_run=True, verbosity=0)
