"""Доступ к платному контенту: бесплатный курс, первый урок-пробник, покупка или подписка."""
from django.utils import timezone

from billing.models import Enrollment, Subscription
from courses.errors import LmsError
from courses.models import Lesson

LESSON_LOCKED = 'Этот урок открывается после покупки курса или подписки'


def has_active_subscription(user, *, now=None) -> bool:
    if not getattr(user, 'is_authenticated', False):
        return False
    moment = timezone.now() if now is None else now
    return Subscription.objects.filter(user=user, active_until__gt=moment).exists()


def has_course_access(user, course, *, now=None) -> bool:
    """Открыт ли пользователю весь курс: бесплатный — всем, платный — после покупки или по подписке."""
    if course.is_free:
        return True
    if not getattr(user, 'is_authenticated', False):
        return False
    if Enrollment.objects.filter(user=user, course=course).exists():
        return True
    return has_active_subscription(user, now=now)


def first_lesson_id(course) -> int | None:
    """Первый урок курса в порядке программы — он открыт всем как пробный."""
    return (
        Lesson.objects.filter(module__course=course)
        .order_by('module__order', 'module__id', 'order', 'id')
        .values_list('id', flat=True)
        .first()
    )


def can_open_lesson(user, course, lesson, *, now=None) -> bool:
    """Урок открыт: есть доступ к курсу целиком или это первый (пробный) урок курса."""
    if has_course_access(user, course, now=now):
        return True
    return lesson.pk == first_lesson_id(course)


def require_step_access(user, step) -> None:
    """Для записи прогресса и ответов: шаг закрытого урока — ошибка locked."""
    lesson = step.lesson
    if not can_open_lesson(user, lesson.module.course, lesson):
        raise LmsError(LESSON_LOCKED, code='locked')
