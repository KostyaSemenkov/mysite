"""Тесты оплаты: витрина цен, корзина, промокоды, мок-оплата, подписка, вебхук."""
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from billing import payments, services
from billing.models import (
    Bundle, Enrollment, Order, OrderItem, Price, PromoCode, Subscription, SubscriptionRequest,
)
from courses.errors import LmsError
from courses.models import Course, Lesson, Module, Step


class BillingBase(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('buyer', password='Strong-pass-123')
        self.course = Course.objects.create(slug='paid', title='Платный курс', description='Описание', is_free=False)
        self.free = Course.objects.create(slug='free', title='Бесплатный курс', is_free=True)
        self.second = Course.objects.create(slug='paid2', title='Второй курс', is_free=False)
        self.price = Price.objects.create(kind=Price.Kind.COURSE, course=self.course, amount=299000)
        Price.objects.create(kind=Price.Kind.COURSE, course=self.second, amount=199000)
        self.bundle = Bundle.objects.create(slug='bundle', title='Набор курсов', description='Два курса')
        self.bundle.courses.add(self.course, self.second)
        self.bundle_price = Price.objects.create(kind=Price.Kind.BUNDLE, bundle=self.bundle, amount=399000)
        self.sub_price = Price.objects.create(
            kind=Price.Kind.SUBSCRIPTION, amount=99000, period_days=30, title='Подписка на месяц'
        )
        self.promo = PromoCode.objects.create(code='START10', discount_percent=10)


class PricingAndCartTests(BillingBase):
    def test_pricing_page_is_public(self):
        r = self.client.get(reverse('billing:pricing'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Платный курс')
        self.assertContains(r, '2 990 ₽')
        self.assertContains(r, 'Набор курсов')
        self.assertContains(r, '3 990 ₽')
        self.assertContains(r, 'Подписка на месяц')
        self.assertContains(r, reverse('login'))

    def test_cart_add_requires_login(self):
        r = self.client.post(reverse('billing:cart_add'), {'kind': 'course', 'slug': 'paid'})
        self.assertEqual(r.status_code, 302)
        self.assertIn('/accounts/login/', r['Location'])

    def test_add_course_to_cart_no_duplicates(self):
        self.client.force_login(self.user)
        self.client.post(reverse('billing:cart_add'), {'kind': 'course', 'slug': 'paid'})
        self.client.post(reverse('billing:cart_add'), {'kind': 'course', 'slug': 'paid'})
        order = Order.objects.get(user=self.user, status='draft')
        self.assertEqual(order.items.count(), 1)
        self.assertEqual(order.items.get().kind, 'course')

    def test_free_course_cannot_be_bought(self):
        self.client.force_login(self.user)
        r = self.client.post(reverse('billing:cart_add'), {'kind': 'course', 'slug': 'free'}, follow=True)
        self.assertContains(r, 'бесплатный')
        self.assertFalse(OrderItem.objects.exists())

    def test_promo_discount_on_cart(self):
        self.client.force_login(self.user)
        self.client.post(reverse('billing:cart_add'), {'kind': 'course', 'slug': 'paid'})
        self.client.post(reverse('billing:cart_promo'), {'code': ' start10 '})
        r = self.client.get(reverse('billing:cart'))
        order = Order.objects.get(user=self.user, status='draft')
        self.assertEqual(order.subtotal, 299000)
        self.assertEqual(order.discount, 29900)
        self.assertEqual(order.total, 269100)
        self.assertContains(r, 'START10')
        self.assertContains(r, '2 691 ₽')

    def test_bundle_price_savings(self):
        catalog = services.pricing_catalog()
        bundle = catalog['bundles'][0]
        self.assertEqual(bundle['savings']['amount'], 99000)
        self.assertEqual(bundle['savings']['percent'], 20)

    def test_invalid_promo_shows_error(self):
        self.client.force_login(self.user)
        self.client.post(reverse('billing:cart_add'), {'kind': 'course', 'slug': 'paid'})
        r = self.client.post(reverse('billing:cart_promo'), {'code': 'NOPE'}, follow=True)
        self.assertContains(r, 'Промокод не найден')
        self.assertEqual(Order.objects.get(user=self.user).discount, 0)


class PaymentFlowTests(BillingBase):
    def setUp(self):
        super().setUp()
        self.module = Module.objects.create(course=self.course, title='М', order=1)
        self.lesson1 = Lesson.objects.create(module=self.module, title='Пробный', order=1)
        self.lesson2 = Lesson.objects.create(module=self.module, title='Закрытый', order=2)
        Step.objects.create(lesson=self.lesson1, kind='theory', title='Шаг 1', order=1, body='Т1')
        self.locked_step = Step.objects.create(lesson=self.lesson2, kind='theory', title='Шаг 2', order=1, body='Т2')

    def _buy_course(self):
        self.client.force_login(self.user)
        self.client.post(reverse('billing:cart_add'), {'kind': 'course', 'slug': 'paid'})
        r = self.client.post(reverse('billing:cart_checkout'))
        self.assertEqual(r.status_code, 302)
        mock_url = r['Location']
        self.assertIn('/payment/mock/mock_', mock_url)
        self.client.get(mock_url)
        r = self.client.post(mock_url, follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Оплата прошла')
        return mock_url

    def test_mock_payment_opens_paid_course(self):
        self._buy_course()
        order = Order.objects.get(user=self.user, status='paid')
        self.assertIsNotNone(order.paid_at)
        self.assertTrue(Enrollment.objects.filter(user=self.user, course=self.course).exists())
        r = self.client.get(reverse('courses:lesson', args=[self.course.slug, self.lesson2.pk]))
        self.assertContains(r, 'Т2')

    def test_mock_page_closed_when_not_mock_mode(self):
        self.client.force_login(self.user)
        self.client.post(reverse('billing:cart_add'), {'kind': 'course', 'slug': 'paid'})
        r = self.client.post(reverse('billing:cart_checkout'))
        mock_url = r['Location']
        with override_settings(LAVA_MOCK=False):
            r = self.client.get(mock_url)
            self.assertEqual(r.status_code, 302)
            self.assertEqual(r['Location'], reverse('billing:cart'))
            self.assertFalse(Enrollment.objects.exists())

    def test_bundle_purchase_enrolls_both_courses(self):
        self.client.force_login(self.user)
        self.client.post(reverse('billing:cart_add'), {'kind': 'bundle', 'slug': 'bundle'})
        r = self.client.post(reverse('billing:cart_checkout'))
        self.client.post(r['Location'])
        courses = set(Enrollment.objects.filter(user=self.user).values_list('course__slug', flat=True))
        self.assertEqual(courses, {'paid', 'paid2'})

    def test_subscription_purchase_and_cancel(self):
        self.client.force_login(self.user)
        r = self.client.post(reverse('billing:subscription_buy'))
        self.assertEqual(r.status_code, 302)
        self.assertIn('/payment/mock/', r['Location'])
        self.client.post(r['Location'])
        sub = Subscription.objects.get(user=self.user)
        self.assertGreater(sub.active_until, timezone.now() + timedelta(days=29))
        self.client.post(reverse('billing:subscription_cancel'))
        sub.refresh_from_db()
        self.assertLessEqual(sub.active_until, timezone.now())

    def test_subscription_without_price_creates_request(self):
        self.sub_price.delete()
        self.client.force_login(self.user)
        r = self.client.post(reverse('billing:subscription_buy'), follow=True)
        self.assertContains(r, 'Заявка на подписку принята')
        self.assertTrue(SubscriptionRequest.objects.filter(user=self.user).exists())

    def test_alternative_page_and_request(self):
        self.client.force_login(self.user)
        r = self.client.get(reverse('billing:payment_alternative'))
        self.assertContains(r, 'Другой способ оплаты')
        self.client.post(reverse('billing:subscription_request'))
        r = self.client.get(reverse('billing:payment_alternative'))
        self.assertContains(r, 'Заявка уже отправлена')

    def test_webhook_completes_order_and_is_idempotent(self):
        self.client.force_login(self.user)
        self.client.post(reverse('billing:cart_add'), {'kind': 'course', 'slug': 'paid'})
        self.client.post(reverse('billing:cart_checkout'))
        order = Order.objects.get(user=self.user, status='draft')
        body = json.dumps({'invoiceId': order.payment_id, 'status': 'success'}).encode()
        sig = payments.sign_payload(body, 'dev-lava-webhook-secret')
        r = self.client.post(reverse('billing:lava_webhook'), data=body,
                             content_type='application/json', HTTP_X_LAVA_SIGNATURE=sig)
        self.assertEqual(r.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')
        self.assertEqual(Enrollment.objects.filter(user=self.user, course=self.course).count(), 1)
        self.client.post(reverse('billing:lava_webhook'), data=body,
                         content_type='application/json', HTTP_X_LAVA_SIGNATURE=sig)
        self.assertEqual(Enrollment.objects.filter(user=self.user, course=self.course).count(), 1)

    def test_webhook_rejects_bad_signature(self):
        body = json.dumps({'invoiceId': 'x', 'status': 'success'}).encode()
        r = self.client.post(reverse('billing:lava_webhook'), data=body,
                             content_type='application/json', HTTP_X_LAVA_SIGNATURE='bad')
        self.assertEqual(r.status_code, 400)


class PromoTests(TestCase):
    def test_create_and_validate_promo(self):
        promo = services.create_promo(percent=15, code='abc')
        self.assertEqual(promo.code, 'ABC')
        self.assertEqual(services.validate_promo('abc').pk, promo.pk)
        with self.assertRaises(LmsError):
            services.create_promo(percent=150)
        with self.assertRaises(LmsError):
            services.create_promo(percent=10, code='ABC')
        promo.is_active = False
        promo.save()
        with self.assertRaises(LmsError) as ctx:
            services.validate_promo('ABC')
        self.assertEqual(ctx.exception.code, 'promo_inactive')
