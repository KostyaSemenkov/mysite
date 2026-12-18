"""Оплата и подписка: каталог цен, наборы, заказы, промокоды, доступы и подписки."""
from django.conf import settings
from django.db import models
from django.utils import timezone

from courses.models import Course


class Bundle(models.Model):
    """Набор курсов, который продаётся со скидкой относительно суммы отдельных курсов."""

    slug = models.SlugField('slug', max_length=100, unique=True, help_text='Часть адреса: /pricing#<slug>')
    title = models.CharField('название', max_length=200)
    description = models.TextField('описание', blank=True)
    courses = models.ManyToManyField(Course, related_name='bundles', verbose_name='курсы')
    is_active = models.BooleanField('действует', default=True)
    created_at = models.DateTimeField('создан', default=timezone.now)

    class Meta:
        verbose_name = 'набор курсов'
        verbose_name_plural = 'наборы курсов'
        ordering = ('id',)

    def __str__(self):
        return self.title


class Price(models.Model):
    """Цена позиции: курса, набора или подписки. Сумма — в минимальных единицах валюты (копейки/центы)."""

    class Kind(models.TextChoices):
        COURSE = 'course', 'курс'
        BUNDLE = 'bundle', 'набор'
        SUBSCRIPTION = 'subscription', 'подписка'

    class Currency(models.TextChoices):
        RUB = 'RUB', '₽'
        USD = 'USD', '$'

    kind = models.CharField('вид', max_length=20, choices=Kind.choices)
    course = models.ForeignKey(
        Course, on_delete=models.CASCADE, null=True, blank=True, related_name='prices', verbose_name='курс'
    )
    bundle = models.ForeignKey(
        Bundle, on_delete=models.CASCADE, null=True, blank=True, related_name='prices', verbose_name='набор'
    )
    currency = models.CharField('валюта', max_length=3, choices=Currency.choices, default=Currency.RUB)
    amount = models.PositiveIntegerField('сумма', help_text='В минимальных единицах валюты: копейки или центы')
    period_days = models.PositiveSmallIntegerField(
        'срок, дней', null=True, blank=True, help_text='Только для подписки'
    )
    title = models.CharField(
        'название', max_length=200, blank=True, help_text='Для подписки; у курса и набора берётся название цели'
    )
    is_active = models.BooleanField('действует', default=True)
    created_at = models.DateTimeField('создана', default=timezone.now)

    class Meta:
        verbose_name = 'цена'
        verbose_name_plural = 'цены'
        ordering = ('-created_at', '-id')
        constraints = [
            models.CheckConstraint(
                condition=(
                    (models.Q(kind='course') & models.Q(course__isnull=False) & models.Q(bundle__isnull=True))
                    | (models.Q(kind='bundle') & models.Q(bundle__isnull=False) & models.Q(course__isnull=True))
                    | (models.Q(kind='subscription') & models.Q(course__isnull=True) & models.Q(bundle__isnull=True))
                ),
                name='billing_price_target_matches_kind',
            ),
            models.CheckConstraint(condition=models.Q(amount__gt=0), name='billing_price_amount_positive'),
        ]

    def __str__(self):
        return f'{self.get_kind_display()} · {self.amount} {self.currency}'


class Order(models.Model):
    """Заказ (корзина): черновик собирает позиции, после оплаты становится paid и открывает доступ."""

    class Status(models.TextChoices):
        DRAFT = 'draft', 'черновик'
        PAID = 'paid', 'оплачен'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='orders', verbose_name='пользователь'
    )
    status = models.CharField('статус', max_length=10, choices=Status.choices, default=Status.DRAFT)
    currency = models.CharField('валюта', max_length=3, choices=Price.Currency.choices, default=Price.Currency.RUB)
    subtotal = models.PositiveIntegerField('без скидки', default=0)
    discount = models.PositiveIntegerField('скидка', default=0)
    total = models.PositiveIntegerField('к оплате', default=0)
    created_at = models.DateTimeField('создан', default=timezone.now)
    updated_at = models.DateTimeField('изменён', auto_now=True)
    paid_at = models.DateTimeField('оплачен', null=True, blank=True)
    payment_id = models.CharField('id платежа', max_length=64, blank=True, default='')
    promo_code = models.ForeignKey(
        'PromoCode', on_delete=models.SET_NULL, null=True, blank=True, related_name='orders',
        verbose_name='промокод',
    )

    class Meta:
        verbose_name = 'заказ'
        verbose_name_plural = 'заказы'
        ordering = ('-created_at', '-id')

    def __str__(self):
        return f'заказ {self.pk} · {self.user} · {self.status}'


class OrderItem(models.Model):
    """Позиция заказа: курс, набор или подписка. Цена берётся из текущего прайса при расчёте."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items', verbose_name='заказ')
    kind = models.CharField('вид', max_length=20, choices=Price.Kind.choices)
    course = models.ForeignKey(
        Course, on_delete=models.CASCADE, null=True, blank=True, related_name='+', verbose_name='курс'
    )
    bundle = models.ForeignKey(
        Bundle, on_delete=models.CASCADE, null=True, blank=True, related_name='+', verbose_name='набор'
    )
    title = models.CharField('название', max_length=200)
    period_days = models.PositiveSmallIntegerField('срок, дней', null=True, blank=True)

    class Meta:
        verbose_name = 'позиция заказа'
        verbose_name_plural = 'позиции заказа'
        ordering = ('id',)
        constraints = [
            models.UniqueConstraint(
                fields=('order', 'course'), condition=models.Q(course__isnull=False),
                name='billing_item_unique_course',
            ),
            models.UniqueConstraint(
                fields=('order', 'bundle'), condition=models.Q(bundle__isnull=False),
                name='billing_item_unique_bundle',
            ),
            models.UniqueConstraint(
                fields=('order',), condition=models.Q(kind='subscription'),
                name='billing_item_unique_subscription',
            ),
        ]

    def __str__(self):
        return f'{self.order_id} · {self.title}'


class PromoCode(models.Model):
    """Промокод: процент скидки, срок действия и лимит использований (считается при оплате)."""

    code = models.CharField('код', max_length=32, unique=True)
    discount_percent = models.PositiveSmallIntegerField('скидка, %')
    valid_until = models.DateTimeField('действует до', null=True, blank=True)
    max_uses = models.PositiveIntegerField('лимит использований', null=True, blank=True, help_text='Пусто — без лимита')
    used_count = models.PositiveIntegerField('использован раз', default=0)
    is_active = models.BooleanField('активен', default=True)
    created_at = models.DateTimeField('создан', default=timezone.now)

    class Meta:
        verbose_name = 'промокод'
        verbose_name_plural = 'промокоды'
        ordering = ('-created_at', '-id')
        constraints = [
            models.CheckConstraint(
                condition=models.Q(discount_percent__gte=1) & models.Q(discount_percent__lte=100),
                name='billing_promo_percent_range',
            ),
        ]

    def __str__(self):
        return f'{self.code} (−{self.discount_percent}%)'


class Enrollment(models.Model):
    """Доступ пользователя к платному курсу: куплен в заказе или выдан вручную."""

    class Source(models.TextChoices):
        ORDER = 'order', 'покупка'
        MANUAL = 'manual', 'выдано вручную'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='enrollments', verbose_name='пользователь'
    )
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='enrollments', verbose_name='курс')
    source = models.CharField('откуда', max_length=10, choices=Source.choices, default=Source.MANUAL)
    order = models.ForeignKey(
        Order, on_delete=models.SET_NULL, null=True, blank=True, related_name='enrollments', verbose_name='заказ'
    )
    granted_at = models.DateTimeField('выдан', default=timezone.now)

    class Meta:
        verbose_name = 'доступ к курсу'
        verbose_name_plural = 'доступы к курсам'
        constraints = [
            models.UniqueConstraint(fields=('user', 'course'), name='billing_enrollment_unique_user_course'),
        ]

    def __str__(self):
        return f'{self.user} · {self.course}'


class Subscription(models.Model):
    """Подписка пользователя: доступ ко всем платным курсам до указанной даты."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='subscriptions', verbose_name='пользователь'
    )
    active_until = models.DateTimeField('активна до')
    created_at = models.DateTimeField('создана', default=timezone.now)
    updated_at = models.DateTimeField('изменена', auto_now=True)

    class Meta:
        verbose_name = 'подписка'
        verbose_name_plural = 'подписки'
        ordering = ('-active_until',)
        constraints = [
            models.UniqueConstraint(fields=('user',), name='billing_subscription_unique_user'),
        ]

    def __str__(self):
        return f'{self.user} до {self.active_until:%Y-%m-%d}'


class SubscriptionRequest(models.Model):
    """Заявка на подписку, если онлайн-оплата недоступна: обрабатывается вручную в админке."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='subscription_requests',
        verbose_name='пользователь',
    )
    created_at = models.DateTimeField('создана', default=timezone.now)
    processed_at = models.DateTimeField('обработана', null=True, blank=True)

    class Meta:
        verbose_name = 'заявка на подписку'
        verbose_name_plural = 'заявки на подписку'
        ordering = ('-created_at', '-id')

    def __str__(self):
        return f'заявка {self.pk} · {self.user}'
