"""Страницы оплаты: витрина цен, корзина, мок-оплата, альтернативная оплата, подписка."""
import json

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from courses.errors import LmsError
from . import checkout as checkout_service
from . import payments, services
from .models import Order, SubscriptionRequest


def _base_url(request) -> str:
    return request.build_absolute_uri('/').rstrip('/')


def pricing(request):
    catalog = services.pricing_catalog()
    return render(request, 'billing/pricing.html', {
        'catalog': catalog,
        'cart_count': services.cart_payload_for(request.user)['items'] if request.user.is_authenticated else [],
    })


@login_required
def cart(request):
    payload = services.cart_payload_for(request.user)
    return render(request, 'billing/cart.html', {
        'cart': payload,
        'lava_mock': settings.LAVA_MOCK,
    })


@require_POST
@login_required
def cart_add(request):
    kind = request.POST.get('kind', '')
    slug = request.POST.get('slug') or None
    try:
        services.add_to_cart(request.user, kind, slug)
    except LmsError as exc:
        messages.error(request, exc.message)
        return redirect('billing:pricing')
    messages.success(request, 'Добавлено в корзину')
    return redirect('billing:cart')


@require_POST
@login_required
def cart_remove(request):
    try:
        services.remove_from_cart(request.user, request.POST.get('kind', ''), request.POST.get('slug') or None)
    except LmsError as exc:
        messages.error(request, exc.message)
    return redirect('billing:cart')


@require_POST
@login_required
def cart_promo(request):
    try:
        services.apply_promo_to_cart(request.user, request.POST.get('code', ''))
    except LmsError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, 'Промокод применён')
    return redirect('billing:cart')


@require_POST
@login_required
def cart_promo_remove(request):
    services.remove_promo_from_cart(request.user)
    return redirect('billing:cart')


@require_POST
@login_required
def cart_checkout(request):
    try:
        result = checkout_service.checkout(request.user, _base_url(request))
    except LmsError as exc:
        messages.error(request, exc.message)
        return redirect('billing:cart')
    return redirect(result['payment_url'])


@login_required
def payment_mock(request, invoice_id):
    if not settings.LAVA_MOCK:
        return redirect('billing:cart')
    order = get_object_or_404(
        Order.objects.select_related('user', 'promo_code').prefetch_related('items__course', 'items__bundle'),
        user=request.user, payment_id=invoice_id,
    )
    if request.method == 'POST':
        changed = checkout_service.complete_order(order)
        messages.success(request, 'Оплата прошла — доступ открыт' if changed else 'Заказ уже оплачен')
        return redirect('lms_me')
    return render(request, 'billing/payment_mock.html', {
        'order': order,
        'items': list(order.items.select_related('course', 'bundle')),
        'formatted_total': services.format_money(order.total, order.currency),
        'formatted_subtotal': services.format_money(order.subtotal, order.currency),
        'formatted_discount': services.format_money(order.discount, order.currency),
    })


@login_required
def payment_alternative(request):
    pending = SubscriptionRequest.objects.filter(user=request.user, processed_at__isnull=True).exists()
    return render(request, 'billing/alternative.html', {'subscription_request_pending': pending})


@require_POST
@login_required
def subscription_request(request):
    SubscriptionRequest.objects.get_or_create(user=request.user, processed_at__isnull=True)
    messages.success(request, 'Заявка на подписку принята — с вами свяжутся для оплаты')
    return redirect('lms_me')


@require_POST
@login_required
def subscription_buy(request):
    try:
        result, code = checkout_service.purchase_subscription(request.user, _base_url(request))
    except LmsError as exc:
        messages.error(request, exc.message)
        return redirect('billing:pricing')
    if code == 202:
        messages.success(request, result['message'])
        return redirect('lms_me')
    return redirect(result['payment_url'])


@require_POST
@login_required
def subscription_cancel(request):
    checkout_service.cancel_subscription(request.user)
    messages.success(request, 'Подписка отменена')
    return redirect('lms_me')


@csrf_exempt
@require_POST
def lava_webhook(request):
    """Вебхук Lava: подпись HMAC-SHA256 сырых байт тела; повтор идемпотентен."""
    body = request.body
    signature = request.headers.get('X-Lava-Signature') or request.META.get('HTTP_X_LAVA_SIGNATURE')
    if not payments.verify_signature(body, signature):
        return HttpResponse(status=400)
    try:
        payload = json.loads(body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return HttpResponse(status=400)
    invoice_id = str(payload.get('invoiceId') or '')
    status = payload.get('status')
    if status == 'success' and invoice_id:
        order = Order.objects.filter(payment_id=invoice_id).first()
        if order is not None:
            checkout_service.complete_order(order)
    return JsonResponse({'ok': True})
