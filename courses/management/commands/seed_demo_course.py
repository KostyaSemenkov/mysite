"""Создаёт или обновляет демо-курс «Основы тестирования ПО» из courses/seed_course_data.py."""
from django.core.management.base import BaseCommand

from courses import seed_course_data
from courses.models import Lesson, Step
from courses.seed import sync_course


class Command(BaseCommand):
    help = 'Создаёт или обновляет демо-курс (1 курс, 2 модуля, 5 уроков, 15 шагов)'

    def handle(self, *args, **options):
        course = sync_course(seed_course_data.COURSE)
        lessons = Lesson.objects.filter(module__course=course).count()
        steps = Step.objects.filter(lesson__module__course=course).count()
        self.stdout.write(self.style.SUCCESS(
            f'Демо-курс «{course.title}» готов: {lessons} уроков, {steps} шагов'
        ))
