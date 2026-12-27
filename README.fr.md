# satim-python

Accepter les paiements par carte **CIB** et **Edahabia** dans n'importe quelle application Python avec SATIM, la passerelle de paiement algérienne. Il fonctionne avec **Django**, **FastAPI** et **Flask**, et contient un **faux serveur SATIM** pour tout essayer sans compte.

**[Essayer la boutique de démonstration](https://satim-demo.onrender.com)** (sans compte, sans carte, sans argent ; la première visite peut prendre une minute) · [English version](README.md)

![La boutique de démonstration : acheter un billet, choisir la réponse de la banque, recevoir le reçu, rembourser dans l'administration](docs/images/demo.gif)

> **Version alpha, testée uniquement sur un simulateur.** Nous n'avons pas de compte SATIM : le code suit la documentation publique et n'a jamais parlé à la vraie passerelle.

- **Un petit cœur :** enregistrer, confirmer, lire et rembourser, en synchrone et asynchrone, entièrement typé, une seule dépendance.
- **Conçu pour ne perdre aucune commande et n'en livrer aucune deux fois :** le résultat vient toujours de SATIM, jamais de la page de retour, et les clients qui ferment la page sont retrouvés.
- **Ce que SATIM demande sur vos pages :** reçu à imprimer, télécharger ou envoyer, messages de refus, numéro vert, en arabe, français et anglais.
- **Des remboursements dans l'administration Django**, avec un verrou contre les doubles remboursements.
- **Un faux serveur SATIM** pour vos tests, utilisable depuis n'importe quel langage.

## L'essayer en une minute

Il faut [uv](https://docs.astral.sh/uv/), mais pas de compte SATIM.

```bash
git clone https://github.com/aachraf94/satim-python
cd satim-python
uv run --no-dev --group demo python demo/manage.py demo
```

Ouvrez <http://127.0.0.1:8000>, achetez un billet et choisissez la fin du paiement : accepté, refusé, abandonné, ou payé par un client qui ne revient jamais. La suite est sur la [page de la démonstration](demo/README.md) (en anglais).

## L'installer

```bash
pip install satim-python
pip install "satim-python[django]"  # ou fastapi, flask
```

## L'utiliser

Lancez le faux serveur avec `python -m satim.fake`, puis :

```python
from satim import SatimClient, new_order_number

satim = SatimClient(
    username="fake",
    password="fake",
    terminal_id="E000000001",
    base_url="http://127.0.0.1:8765/payment/rest",
)

order = satim.register(
    order_number=new_order_number(), amount=1500, return_url="https://shop.dz/return"
)
# Enregistrez order.order_id, puis envoyez le client vers order.form_url

payment = satim.confirm(order.order_id)
if payment.is_paid and payment.amount == 1500:
    ...  # Livrez la commande, une seule fois
```

- **Utilisez un nouveau numéro de commande à chaque tentative.** `new_order_number()` génère 10 caractères aléatoires. Un numéro peut se répéter. Gardez une contrainte d’unicité sur ce numéro dans votre base de données.
- **Les montants sont en dinars**, en `int` ou `Decimal`. Un `float` est refusé.
- **Ne faites jamais confiance à la page de retour.** Le client peut ouvrir son adresse sans payer : seul `confirm()` dit la vérité.
- **Confirmez aussi pour les clients qui ne reviennent jamais.** SATIM ne rappelle pas votre application et annule un paiement que personne ne confirme.
- **`satim.status(order_id)`** lit un paiement sans le confirmer, et **`satim.refund(order_id, 500)`** rembourse.
- **Gardez une seule langue.** `language="ar"`, `"fr"` (par défaut) ou `"en"` se donne au client, ou à chaque appel : la même pour `register` et `confirm`.
- **Asynchrone :** `AsyncSatimClient` a les mêmes appels, avec `await`.

Une carte refusée est un résultat normal : `payment.is_refused`, avec le texte de SATIM pour le client dans `payment.message`. Les vrais problèmes lèvent une `SatimError` :

| Erreur | Sens |
|---|---|
| `SatimValidationError` | Données incorrectes. Rien n'a été envoyé. |
| `SatimApiError` | SATIM a refusé l'appel. Voir `code` et `message`. |
| `SatimConnectionError` | Pas de réponse. L'appel a pu aboutir quand même : vérifiez le paiement avant de refaire un remboursement. |
| `SatimResponseError` | Une réponse illisible. Même conseil. |

## Django

```python
from satim.django.models import Payment
from satim.django.signals import payment_paid


def pay(request, order):
    payment = Payment.objects.start(request=request, amount=order.total, reference=str(order.pk))
    return redirect(payment.form_url)


@receiver(payment_paid)  # envoyé une seule fois, quand SATIM dit que l'argent a été pris
def deliver(payment, **kwargs):
    Order.objects.filter(pk=payment.reference).update(is_paid=True)
```

Vous avez aussi la page de résultat avec son reçu (impression, PDF, e-mail) en arabe, français et anglais, une administration qui cherche et rembourse les paiements, et `manage.py satim_reconcile` pour les clients qui ne reviennent jamais. Voir le [guide Django](docs/django.md) (en anglais).

## FastAPI et Flask

```python
from satim.fastapi import satim_router  # ou : from satim.flask import satim_blueprint

app.include_router(satim_router(satim, merchant="My shop", on_result=on_result), prefix="/payments")
```

Ces routes reçoivent le client, demandent le résultat à SATIM, appellent votre fonction `on_result(payment)` et affichent le reçu avec son PDF. Voir le [guide](docs/fastapi-and-flask.md) (en anglais) et les [exemples](examples).

## Tester votre application

Le faux serveur fonctionne aussi dans vos tests, sur un port libre :

```python
from satim import SatimClient, new_order_number
from satim.fake import FakeSatim


def test_payment():
    with FakeSatim() as fake, SatimClient(**fake.settings) as satim:
        order = satim.register(
            order_number=new_order_number(), amount=1500, return_url="https://shop.dz/return"
        )
        fake.pay(order.order_id)  # ou fake.refuse(...), ou fake.expire(...)
        assert satim.confirm(order.order_id).is_paid
```

La suite est dans le [guide du faux serveur](docs/fake-server.md) (en anglais).

## Avec un vrai compte

Utilisez vos identifiants et, comme `base_url`, `CERTIFICATION_URL` (par défaut), `STAGING_URL` ou `PRODUCTION_URL`. Les sources publiques ne sont pas d'accord sur certaines adresses : comparez-les avec le guide fourni par SATIM. Tout est modifiable :

```python
from satim import Endpoints, SatimClient

SatimClient(..., base_url="https://...", endpoints=Endpoints(confirm="/confirmOrder.do"))
```

L'argent va de SATIM au marchand. Ce paquet ne détient jamais d'argent et ne voit jamais les numéros de carte : le client les saisit sur la page de SATIM.

## Feuille de route

- [x] Client de base, synchrone et asynchrone
- [x] Faux serveur SATIM
- [x] Django : modèle de paiement, administration, pages de retour, reçu, commande qui revérifie les paiements inachevés
- [x] Boutique de démonstration, à lancer sur votre ordinateur
- [x] FastAPI et Flask
- [x] Première version sur PyPI
- [x] [Boutique de démonstration en ligne](https://satim-demo.onrender.com)
- [ ] Essai avec un vrai compte SATIM : [pouvez-vous aider ?](CONTRIBUTING.md)

## Documentation

En anglais :

- [Django](docs/django.md)
- [FastAPI et Flask](docs/fastapi-and-flask.md)
- [Le faux serveur SATIM](docs/fake-server.md)
- [Ce que nous savons de l'API SATIM](docs/satim-api.md), et ce qui reste incertain
- [Contribuer](CONTRIBUTING.md) et [journal des versions](CHANGELOG.md)

## Avertissement

Projet indépendant, sans lien avec SATIM ni le GIE Monétique, ni approuvé ou certifié par eux. Chaque marchand doit toujours passer les tests officiels avant la mise en production.

## Licence

[MIT](LICENSE). Les polices du reçu PDF, [Tajawal](src/satim/receipts/fonts/OFL.txt) et une petite partie de [Noto Sans](src/satim/receipts/fonts/OFL-NotoSans.txt), ont leur propre licence libre.
