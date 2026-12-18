from django.urls import path

from . import views

app_name = 'courses'

urlpatterns = [
    path('', views.course_list, name='course_list'),
    path('step/<int:step_id>/check/', views.check_step, name='check_step'),
    path('step/<int:step_id>/learned/', views.learn_step, name='learn_step'),
    path('<slug:slug>/', views.course_detail, name='course_detail'),
    path('<slug:slug>/lesson/<int:lesson_id>/', views.lesson, name='lesson'),
    path('<slug:slug>/review/', views.review_submit, name='review_submit'),
]
