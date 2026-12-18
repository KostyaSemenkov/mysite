"""Каталог цен, промокоды и корзина."""
import secrets

from django.utils import timezone

from courses.errors import LmsError
from courses.models import Course
from .models import Bundle, Order, OrderItem, Price, PromoCode

PROMO_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
PROMO_CODE_LENGTH = 8


def format_money(amount: int, currency: str) -> str:
    """Сумма в минимальных единицах → строка для витрины: 299000 RUB → «2 990 ₽», 3900 USD → «$39»."""
    major, minor = divmod(amount, 100)
    whole = f'{major:,}'.replace(',', ' ')
    if currency == Price.Currency.USD:
        return f'${whole}' if minor == 0 else f'${whole}.{minor:02d}'
    return f'{whole} ₽' if minor == 0 else f'{whole},{minor:02d} ₽'


def money(amount: int, currency: str) -> dict:
    return {'amount': amount, 'currency': currency, 'formatted': format_money(amount, currency)}


def active_price(*, course_id: int | None = None, bundle_id: int | None = None, subscription: bool = False):
    """Действующая цена позиции: последняя из активных по времени создания."""
    prices = Price.objects.filter(is_active=True)
    if subscription:
        prices = prices.filter(kind=Price.Kind.SUBSCRIPTION)
    elif bundle_id is not None:
        prices = prices.filter(kind=Price.Kind.BUNDLE, bundle_id=bundle_id)
    else:
        prices = prices.filter(kind=Price.Kind.COURSE, course_id=course_id)
    return prices.order_by('-created_at', '-id').first()


def bundle_savings(bundle: Bundle) -> dict | None:
    """Сколько экономит набор: сумма цен его курсов против цены набора (в одной валюте)."""
    price = active_price(bundle_id=bundle.pk)
    if price is None:
        return None
    full = 0
    for course in bundle.courses.all():
        course_price = active_price(course_id=course.pk)
        if course_price is not None and course_price.currency == price.currency:
            full += course_price.amount
    saved = max(full - price.amount, 0)
    percent = round(saved * 100 / full) if full > 0 and saved > 0 else 0
    return {'price': price, 'full': full, 'saved': saved, 'percent': percent, 'currency': price.currency}


def pricing_catalog() -> dict:
    """Витрина цен: платные курсы, активные наборы с экономией и подписка."""
    courses = []
    for course in Course.objects.filter(is_free=False).order_by('id'):
        price = active_price(course_id=course.pk)
        if price is None:
            continue
        courses.append({
            'object': course,
            'slug': course.slug,
            'title': course.title,
            'description': course.description,
            'price': money(price.amount, price.currency),
        })

    bundles = []
    for bundle in Bundle.objects.filter(is_active=True).prefetch_related('courses').order_by('id'):
        savings = bundle_savings(bundle)
        if savings is None:
            continue
        currency = savings['currency']
        bundles.append({
            'object': bundle,
            'slug': bundle.slug,
            'title': bundle.title,
            'description': bundle.description,
            'courses': list(bundle.courses.all()),
            'price': money(savings['price'].amount, currency),
            'full_price': money(savings['full'], currency),
            'savings': {
                'amount': savings['saved'],
                'percent': savings['percent'],
                'formatted': format_money(savings['saved'], currency),
            },
        })

    subscription = None
    sub_price = active_price(subscription=True)
    if sub_price is not None:
        subscription = {
            'title': sub_price.title or 'Подписка',
            'description': 'Доступ ко всем платным курсам на срок подписки.',
            'price': money(sub_price.amount, sub_price.currency),
            'period_days': sub_price.period_days,
        }
    return {'courses': courses, 'bundles': bundles, 'subscription': subscription}


def normalize_code(code: str) -> str:
    return code.strip().upper()


def generate_promo_code(length: int = PROMO_CODE_LENGTH) -> str:
    for _ in range(20):
        code = ''.join(secrets.choice(PROMO_ALPHABET) for _ in range(length))
        if not PromoCode.objects.filter(code=code).exists():
            return code
    raise RuntimeError('Не удалось сгенерировать уникальный промокод')


def create_promo(*, percent: int, code: str | None = None, max_uses: int | None = None,
                 valid_until=None, is_active: bool = True) -> PromoCode:
    if not 1 <= percent <= 100:
        raise LmsError('Скидка должна быть от 1 до 100 процентов', code='invalid')
    normalized = normalize_code(code) if code else generate_promo_code()
    if PromoCode.objects.filter(code=normalized).exists():
        raise LmsError('Такой промокод уже есть', code='promo_exists')
    return PromoCode.objects.create(
        code=normalized, discount_percent=percent, max_uses=max_uses,
        valid_until=valid_until, is_active=is_active,
    )


def validate_promo(code: str | None, *, now=None) -> PromoCode:
    """Промокод существует, активен, не истёк и не исчерпан; иначе LmsError с понятным сообщением."""
    normalized = normalize_code(code or '')
    if not normalized:
        raise LmsError('Введите промокод', code='promo_not_found')
    promo = PromoCode.objects.filter(code=normalized).first()
    if promo is None:
        raise LmsError('Промокод не найден', code='promo_not_found')
    moment = timezone.now() if now is None else now
    if not promo.is_active:
        raise LmsError('Промокод не действует', code='promo_inactive')
    if promo.valid_until is not None and promo.valid_until <= moment:
        raise LmsError('Срок действия промокода истёк', code='promo_expired')
    if promo.max_uses is not None and promo.used_count >= promo.max_uses:
        raise LmsError('Промокод больше не действует', code='promo_exhausted')
    return promo


# ── Корзина и заказы ────────────────────────────────────────────────────────

def empty_cart_payload(currency: str = Price.Currency.RUB) -> dict:
    return {
        'items': [],
        'promo': None,
        'subtotal': money(0, currency),
        'discount': money(0, currency),
        'total': money(0, currency),
    }


def _find_draft(user) -> Order | None:
    return Order.objects.filter(user=user, status=Order.Status.DRAFT).order_by('-id').first()


def draft_order(user) -> Order:
    order = _find_draft(user)
    if order is None:
        order = Order.objects.create(user=user, currency=Price.Currency.RUB)
    return order


def _item_price(item: OrderItem) -> Price | None:
    if item.kind == Price.Kind.COURSE and item.course_id:
        return active_price(course_id=item.course_id)
    if item.kind == Price.Kind.BUNDLE and item.bundle_id:
        return active_price(bundle_id=item.bundle_id)
    if item.kind == Price.Kind.SUBSCRIPTION:
        return active_price(subscription=True)
    return None


def recalculate(order: Order) -> dict:
    """Пересчитать суммы черновика по текущим ценам и вернуть то, что видит корзина."""
    priced = []
    for item in order.items.select_related('course', 'bundle'):
        price = _item_price(item)
        if price is not None:
            priced.append((item, price))
    currency = priced[0][1].currency if priced else order.currency
    subtotal = sum(price.amount for _, price in priced)

    promo_payload = None
    discount = 0
    if order.promo_code_id:
        try:
            promo = validate_promo(order.promo_code.code)
        except LmsError:
            promo = None  # промокод истёк или исчерпан — считаем без скидки
        if promo is not None:
            discount = (subtotal * promo.discount_percent + 50) // 100 if subtotal > 0 else 0
            promo_payload = {'code': promo.code, 'discount_percent': promo.discount_percent}

    total = max(subtotal - discount, 0)
    order.currency = currency
    order.subtotal = subtotal
    order.discount = discount
    order.total = total
    order.save(update_fields=('currency', 'subtotal', 'discount', 'total', 'updated_at'))

    return {
        'items': [
            {
                'kind': item.kind,
                'slug': item.course.slug if item.course_id else (item.bundle.slug if item.bundle_id else None),
                'title': item.title,
                'price': money(price.amount, price.currency),
            }
            for item, price in priced
        ],
        'promo': promo_payload,
        'subtotal': money(subtotal, currency),
        'discount': money(discount, currency),
        'total': money(total, currency),
    }


def cart_payload_for(user) -> dict:
    order = _find_draft(user)
    return empty_cart_payload() if order is None else recalculate(order)


def _cart_currency(order: Order) -> str | None:
    for item in order.items.select_related('course', 'bundle'):
        price = _item_price(item)
        if price is not None:
            return price.currency
    return None


def _check_currency(current: str | None, incoming: str) -> None:
    if current is not None and current != incoming:
        raise LmsError('Позиции в разных валютах — оформите их отдельными заказами', code='currency_mismatch')


def add_to_cart(user, kind: str, slug: str | None = None) -> Order:
    """Добавить курс, набор или подписку в корзину. Повторное добавление ничего не дублирует."""
    order = draft_order(user)
    currency = _cart_currency(order)
    if kind == Price.Kind.SUBSCRIPTION:
        price = active_price(subscription=True)
        if price is None:
            raise LmsError('Подписка сейчас не продаётся', code='not_for_sale')
        _check_currency(currency, price.currency)
        OrderItem.objects.get_or_create(
            order=order, kind=kind,
            defaults={'title': price.title or 'Подписка', 'period_days': price.period_days},
        )
    elif kind == Price.Kind.COURSE:
        course = Course.objects.filter(slug=slug).first()
        if course is None:
            raise LmsError('Курс не найден', code='not_found')
        if course.is_free:
            raise LmsError('Этот курс бесплатный — покупать его не нужно', code='invalid')
        price = active_price(course_id=course.pk)
        if price is None:
            raise LmsError('Курс сейчас не продаётся', code='not_for_sale')
        _check_currency(currency, price.currency)
        OrderItem.objects.get_or_create(order=order, course=course, defaults={'kind': kind, 'title': course.title})
    elif kind == Price.Kind.BUNDLE:
        bundle = Bundle.objects.filter(slug=slug, is_active=True).first()
        if bundle is None:
            raise LmsError('Набор не найден', code='not_found')
        price = active_price(bundle_id=bundle.pk)
        if price is None:
            raise LmsError('Набор сейчас не продаётся', code='not_for_sale')
        _check_currency(currency, price.currency)
        OrderItem.objects.get_or_create(order=order, bundle=bundle, defaults={'kind': kind, 'title': bundle.title})
    else:
        raise LmsError('Неизвестный вид позиции', code='invalid')
    return order


def remove_from_cart(user, kind: str, slug: str | None = None) -> Order:
    order = draft_order(user)
    items = order.items.all()
    if kind == Price.Kind.SUBSCRIPTION:
        items.filter(kind=kind).delete()
    elif kind == Price.Kind.COURSE:
        items.filter(kind=kind, course__slug=slug).delete()
    elif kind == Price.Kind.BUNDLE:
        items.filter(kind=kind, bundle__slug=slug).delete()
    else:
        raise LmsError('Неизвестный вид позиции', code='invalid')
    return order


def apply_promo_to_cart(user, code: str) -> Order:
    promo = validate_promo(code)
    order = draft_order(user)
    order.promo_code = promo
    order.save(update_fields=('promo_code', 'updated_at'))
    return order


def remove_promo_from_cart(user) -> Order:
    order = draft_order(user)
    if order.promo_code_id:
        order.promo_code = None
        order.save(update_fields=('promo_code', 'updated_at'))
    return order
