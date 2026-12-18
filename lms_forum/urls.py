from django.urls import path

from . import views

app_name = 'lms_forum'

urlpatterns = [
    path('step/<int:step_id>/discuss/', views.post_create, name='post_create'),
    path('post/<int:post_id>/reply/', views.reply_create, name='reply_create'),
    path('post/<int:post_id>/edit/', views.post_edit, name='post_edit'),
    path('post/<int:post_id>/delete/', views.post_delete, name='post_delete'),
    path('post/<int:post_id>/useful/', views.post_useful, name='post_useful'),
    path('post/<int:post_id>/report/', views.post_report, name='post_report'),
    path('post/<int:post_id>/hide/', views.post_hide_author, name='post_hide_author'),
    path('reply/<int:reply_id>/edit/', views.reply_edit, name='reply_edit'),
    path('reply/<int:reply_id>/delete/', views.reply_delete, name='reply_delete'),
    path('reply/<int:reply_id>/useful/', views.reply_useful, name='reply_useful'),
    path('reply/<int:reply_id>/report/', views.reply_report, name='reply_report'),
]
