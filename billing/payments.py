"""Платёжный провайдер: Lava за интерфейсом. По умолчанию — мок: реальных списаний нет."""
import hashlib
import hmac
import json
import secrets
import urllib.request
from dataclasses import dataclass

from django.conf import settings

from courses.errors import LmsError

SIGNATURE_HEADER = 'X-Lava-Signature'
UNAVAILABLE = 'Платёжный сервис недоступен. Попробуйте позже'


@dataclass(frozen=True)
class Invoice:
    invoice_id: str
    payment_url: str


class MockPaymentProvider:
    """Мок: инвойс со случайным id, «оплата» — на странице /payment/mock/<id>/."""

    def create_invoice(self, order, base_url: str) -> Invoice:
        invoice_id = f'mock_{secrets.token_urlsafe(16)}'
        return Invoice(invoice_id=invoice_id, payment_url=f'{base_url}/payment/mock/{invoice_id}/')


class LavaPaymentProvider:
    """Боевой Lava: создаёт инвойс запросом к API; адрес и ключ — из окружения."""

    def create_invoice(self, order, base_url: str) -> Invoice:
        body = json.dumps({
            'orderId': str(order.pk),
            'amount': order.total,
            'currency': order.currency,
            'successUrl': f'{base_url}/me/',
            'failUrl': f'{base_url}/cart/',
        }).encode('utf-8')
        request = urllib.request.Request(
            settings.LAVA_API_URL, data=body, method='POST',
            headers={
                'Content-Type': 'application/json',
                'Accept': 'application/json',
                'Authorization': f'Bearer {settings.LAVA_SECRET_KEY}',
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                data = json.loads(response.read().decode('utf-8'))
            return Invoice(invoice_id=str(data['id']), payment_url=str(data['paymentUrl']))
        except (OSError, ValueError, KeyError) as error:
            raise LmsError(UNAVAILABLE, code='payment_unavailable') from error


def get_provider():
    return MockPaymentProvider() if settings.LAVA_MOCK else LavaPaymentProvider()


def sign_payload(body: bytes, secret: str | None = None) -> str:
    key = (settings.LAVA_WEBHOOK_SECRET if secret is None else secret).encode('utf-8')
    return hmac.new(key, body, hashlib.sha256).hexdigest()


def verify_signature(body: bytes, signature: str | None) -> bool:
    if not signature:
        return False
    return hmac.compare_digest(sign_payload(body), signature.strip().lower())
