"""Оформление заказа: счёт у провайдера, оплата и выдача доступа; подписка."""
from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from courses.errors import LmsError
from . import payments
from .models import Enrollment, Order, Price, PromoCode, Subscription, SubscriptionRequest
from .services import active_price, add_to_cart, recalculate

EMPTY_CART = 'Корзина пуста'
PROMO_GONE = 'Промокод больше не действует — снимите его или примените другой'


def checkout(user, base_url: str) -> dict:
    """Выставить счёт на оплату текущей корзины. Возвращает {payment_url}."""
    order = Order.objects.filter(user=user, status=Order.Status.DRAFT).order_by('-id').first()
    if order is None:
        raise LmsError(EMPTY_CART, code='cart_empty')
    cart = recalculate(order)
    if not cart['items']:
        raise LmsError(EMPTY_CART, code='cart_empty')
    if order.promo_code_id and cart['promo'] is None:
        raise LmsError(PROMO_GONE, code='promo_invalid')
    invoice = payments.get_provider().create_invoice(order, base_url)
    order.payment_id = invoice.invoice_id
    order.save(update_fields=('payment_id', 'updated_at'))
    return {'payment_url': invoice.payment_url}


def complete_order(order: Order, *, now=None) -> bool:
    """Заказ оплачен: отметить paid, выдать доступ и учесть промокод. Идемпотентна."""
    with transaction.atomic():
        locked = Order.objects.select_for_update().get(pk=order.pk)
        if locked.status == Order.Status.PAID:
            return False
        moment = timezone.now() if now is None else now
        locked.status = Order.Status.PAID
        locked.paid_at = moment
        locked.save(update_fields=('status', 'paid_at', 'updated_at'))
        for item in locked.items.all():
            if item.kind == Price.Kind.COURSE and item.course_id:
                Enrollment.objects.get_or_create(
                    user=locked.user, course_id=item.course_id,
                    defaults={'source': Enrollment.Source.ORDER, 'order': locked},
                )
            elif item.kind == Price.Kind.BUNDLE and item.bundle_id:
                for course in item.bundle.courses.all():
                    Enrollment.objects.get_or_create(
                        user=locked.user, course_id=course.pk,
                        defaults={'source': Enrollment.Source.ORDER, 'order': locked},
                    )
            elif item.kind == Price.Kind.SUBSCRIPTION:
                days = item.period_days or 30
                subscription, _ = Subscription.objects.get_or_create(
                    user=locked.user, defaults={'active_until': moment}
                )
                base = max(subscription.active_until, moment)
                subscription.active_until = base + timedelta(days=days)
                subscription.save(update_fields=('active_until', 'updated_at'))
        if locked.promo_code_id:
            PromoCode.objects.filter(pk=locked.promo_code_id).update(used_count=F('used_count') + 1)
        return True


def subscription_status(user, *, now=None) -> dict:
    moment = timezone.now() if now is None else now
    subscription = Subscription.objects.filter(user=user).first()
    return {
        'active': subscription is not None and subscription.active_until > moment,
        'active_until': subscription.active_until if subscription else None,
    }


def purchase_subscription(user, base_url: str) -> tuple[dict, int]:
    """Оформить подписку: счёт на оплату или заявка, если онлайн-оплата не настроена."""
    price = active_price(subscription=True)
    if price is None:
        request_obj = SubscriptionRequest.objects.create(user=user)
        return {
            'fallback': True,
            'request_id': request_obj.pk,
            'message': 'Заявка на подписку принята — с вами свяжутся для оплаты',
        }, 202
    add_to_cart(user, Price.Kind.SUBSCRIPTION)
    return checkout(user, base_url), 200


def cancel_subscription(user, *, now=None) -> dict:
    moment = timezone.now() if now is None else now
    Subscription.objects.filter(user=user, active_until__gt=moment).update(
        active_until=moment, updated_at=moment
    )
    return subscription_status(user, now=moment)
