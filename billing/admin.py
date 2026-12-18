from django.contrib import admin

from .models import (
    Bundle, Enrollment, Order, OrderItem, Price, PromoCode, Subscription, SubscriptionRequest,
)


@admin.register(Bundle)
class BundleAdmin(admin.ModelAdmin):
    list_display = ('title', 'slug', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('slug', 'title')
    filter_horizontal = ('courses',)


@admin.register(Price)
class PriceAdmin(admin.ModelAdmin):
    list_display = ('kind', 'title', 'course', 'bundle', 'amount', 'currency', 'is_active', 'created_at')
    list_select_related = ('course', 'bundle')
    list_filter = ('kind', 'currency', 'is_active')
    search_fields = ('title', 'course__title', 'bundle__title')
    raw_id_fields = ('course', 'bundle')


@admin.register(PromoCode)
class PromoCodeAdmin(admin.ModelAdmin):
    list_display = ('code', 'discount_percent', 'used_count', 'max_uses', 'valid_until', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('code',)
    readonly_fields = ('used_count', 'created_at')


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    raw_id_fields = ('course', 'bundle')
    readonly_fields = ('kind', 'title', 'period_days')


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'status', 'total', 'currency', 'promo_code', 'created_at', 'paid_at')
    list_select_related = ('user', 'promo_code')
    list_filter = ('status', 'currency')
    search_fields = ('user__username', 'payment_id')
    raw_id_fields = ('user', 'promo_code')
    readonly_fields = ('created_at', 'updated_at', 'paid_at')
    inlines = (OrderItemInline,)


@admin.register(Enrollment)
class EnrollmentAdmin(admin.ModelAdmin):
    """Ручная выдача доступа: выберите пользователя и курс — доступ откроется сразу."""

    list_display = ('user', 'course', 'source', 'order', 'granted_at')
    list_select_related = ('user', 'course', 'order')
    list_filter = ('source',)
    search_fields = ('user__username', 'course__title')
    raw_id_fields = ('user', 'course', 'order')
    readonly_fields = ('granted_at',)


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ('user', 'active_until', 'created_at', 'updated_at')
    list_select_related = ('user',)
    search_fields = ('user__username',)
    raw_id_fields = ('user',)
    readonly_fields = ('created_at', 'updated_at')


@admin.register(SubscriptionRequest)
class SubscriptionRequestAdmin(admin.ModelAdmin):
    list_display = ('user', 'created_at', 'processed_at')
    list_select_related = ('user',)
    list_filter = ('processed_at',)
    search_fields = ('user__username',)
    raw_id_fields = ('user',)
    readonly_fields = ('created_at',)
