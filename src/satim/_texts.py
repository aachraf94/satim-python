"""What the customer reads, in the three languages of SATIM.

SATIM asks for one language from the order to the receipt, so every page and the PDF use this.
"""

from dataclasses import dataclass

from satim._api import Language


@dataclass(frozen=True, slots=True, kw_only=True)
class Texts:
    paid: str
    refused: str
    refused_text: str
    pending: str
    pending_text: str
    receipt: str
    merchant: str
    order_number: str
    order_id: str
    approval_code: str
    date: str
    amount: str
    refunded: str
    method: str
    method_name: str
    card: str
    help: str
    print: str
    download: str
    email: str
    send: str
    email_sent: str
    email_failed: str
    email_subject: str
    email_body: str
    back: str
    amount_to_pay: str
    terms: str
    terms_link: str
    payment_terms_link: str
    pay: str
    redirect_notice: str


TEXTS: dict[Language, Texts] = {
    "en": Texts(
        paid="Payment accepted",
        refused="Payment refused",
        refused_text="Your transaction was rejected.",
        pending="Payment being checked",
        pending_text="We do not have the bank's answer yet. Do not pay again: "
        "this page updates by itself.",
        receipt="Payment receipt",
        merchant="Merchant",
        order_number="Order number",
        order_id="Transaction ID",
        approval_code="Authorisation number",
        date="Date and time",
        amount="Amount",
        refunded="Refunded",
        method="Payment method",
        method_name="CIB / Edahabia",
        card="Card",
        help="Problem with your CIB card? Call SATIM's toll-free number: 3020.",
        print="Print",
        download="Download the PDF",
        email="E-mail address",
        send="Send the receipt",
        email_sent="The receipt was sent.",
        email_failed="The receipt was not sent. Check the address, or download the PDF.",
        email_subject="Payment receipt",
        email_body="Hello,\n\nHere is the receipt of your payment.",
        back="Back to the shop",
        amount_to_pay="Amount to pay",
        terms="I have read and accept the general terms of online payment and the terms of sale",
        terms_link="Read the terms of sale",
        payment_terms_link="Read the general terms of online payment",
        pay="Pay by CIB / Edahabia card",
        redirect_notice="You will enter your card on SATIM's secure page.",
    ),
    "fr": Texts(
        paid="Paiement accepté",
        refused="Paiement refusé",
        refused_text="Votre transaction a été rejetée.",
        pending="Paiement en cours de vérification",
        pending_text="Nous n'avons pas encore la réponse de la banque. Ne payez pas une "
        "deuxième fois : cette page se met à jour toute seule.",
        receipt="Reçu de paiement",
        merchant="Marchand",
        order_number="Numéro de commande",
        order_id="Identifiant de la transaction",
        approval_code="Numéro d'autorisation",
        date="Date et heure",
        amount="Montant",
        refunded="Remboursé",
        method="Mode de paiement",
        method_name="CIB / Edahabia",
        card="Carte",
        help="Un problème avec votre carte CIB ? Appelez le numéro vert de la SATIM : 3020.",
        print="Imprimer",
        download="Télécharger le PDF",
        email="Adresse e-mail",
        send="Envoyer le reçu",
        email_sent="Le reçu a été envoyé.",
        email_failed="Le reçu n'a pas été envoyé. Vérifiez l'adresse ou téléchargez le PDF.",
        email_subject="Reçu de paiement",
        email_body="Bonjour,\n\nVoici le reçu de votre paiement.",
        back="Retour à la boutique",
        amount_to_pay="Montant à payer",
        terms="J'ai lu et j'accepte les conditions générales de paiement en ligne "
        "et les conditions générales de vente",
        terms_link="Lire les conditions générales de vente",
        payment_terms_link="Lire les conditions générales de paiement en ligne",
        pay="Payer par carte CIB / Edahabia",
        redirect_notice="Vous saisirez votre carte sur la page sécurisée de la SATIM.",
    ),
    "ar": Texts(
        paid="تم قبول الدفع",
        refused="تم رفض الدفع",
        refused_text="تم رفض معاملتك.",
        pending="جارٍ التحقق من الدفع",
        pending_text="لم نتلق رد البنك بعد. لا تدفع مرة ثانية: يتم تحديث هذه الصفحة تلقائيا.",
        receipt="وصل الدفع",
        merchant="التاجر",
        order_number="رقم الطلب",
        order_id="معرف المعاملة",
        approval_code="رقم الترخيص",
        date="التاريخ والوقت",
        amount="المبلغ",
        refunded="المبلغ المسترجع",
        method="طريقة الدفع",
        method_name="CIB / الذهبية",
        card="البطاقة",
        help="هل لديك مشكلة في بطاقتك CIB؟ اتصل بالرقم الأخضر لساتيم: 3020.",
        print="طباعة",
        download="تحميل PDF",
        email="البريد الإلكتروني",
        send="إرسال الوصل",
        email_sent="تم إرسال الوصل.",
        email_failed="لم يتم إرسال الوصل. تحقق من العنوان أو حمّل ملف PDF.",
        email_subject="وصل الدفع",
        email_body="مرحبا،\n\nتجدون مرفقا وصل الدفع الخاص بكم.",
        back="العودة إلى المتجر",
        amount_to_pay="المبلغ الواجب دفعه",
        terms="قرأت الشروط العامة للدفع الإلكتروني والشروط العامة للبيع وأوافق عليها",
        terms_link="قراءة الشروط العامة للبيع",
        payment_terms_link="قراءة الشروط العامة للدفع الإلكتروني",
        pay="الدفع ببطاقة CIB / الذهبية",
        redirect_notice="ستدخل معلومات بطاقتك في صفحة ساتيم الآمنة.",
    ),
}
