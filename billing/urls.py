from django.urls import path

from . import views

app_name = 'billing'

urlpatterns = [
    path('pricing/', views.pricing, name='pricing'),
    path('cart/', views.cart, name='cart'),
    path('cart/add/', views.cart_add, name='cart_add'),
    path('cart/remove/', views.cart_remove, name='cart_remove'),
    path('cart/promo/', views.cart_promo, name='cart_promo'),
    path('cart/promo/remove/', views.cart_promo_remove, name='cart_promo_remove'),
    path('cart/checkout/', views.cart_checkout, name='cart_checkout'),
    path('payment/mock/<str:invoice_id>/', views.payment_mock, name='payment_mock'),
    path('payment/alternative/', views.payment_alternative, name='payment_alternative'),
    path('payment/alternative/request/', views.subscription_request, name='subscription_request'),
    path('subscription/buy/', views.subscription_buy, name='subscription_buy'),
    path('subscription/cancel/', views.subscription_cancel, name='subscription_cancel'),
    path('payments/webhook/lava/', views.lava_webhook, name='lava_webhook'),
]
