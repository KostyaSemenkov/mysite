"""Тесты ядра обучения: курсы, проверка ответов, прогресс, сертификаты, доступ и отзывы."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from billing.models import Enrollment, Price, Subscription
from courses import services
from courses.models import (
    Attempt, Choice, Course, CourseCertificate, CoursePosition, CourseReview, Lesson, Module,
    Progress, Question, Step,
)
from gamification.models import XpEvent


class LmsTestBase(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('student', password='Strong-pass-123')
        self.course = Course.objects.create(
            slug='test-course', title='Тестовый курс', description='Описание курса', is_free=True
        )
        self.module = Module.objects.create(course=self.course, title='Модуль 1', order=1)
        self.lesson = Lesson.objects.create(module=self.module, title='Урок 1', order=1)
        self.theory = Step.objects.create(
            lesson=self.lesson, kind=Step.Kind.THEORY, title='Теория шаг', order=1, body='# Заголовок\n\nТекст теории'
        )

    def make_quiz(self, *, lesson=None, order=2, title='Испытание', kind='single', choices=None,
                  answer_text='', explanation='Пояснение'):
        lesson = lesson or self.lesson
        step = Step.objects.create(lesson=lesson, kind=Step.Kind.QUIZ, title=title, order=order)
        question = Question.objects.create(
            step=step, kind=kind, text=f'Вопрос: {title}', explanation=explanation, answer_text=answer_text
        )
        for idx, (text, is_correct) in enumerate(choices or (), start=1):
            Choice.objects.create(question=question, text=text, order=idx, is_correct=is_correct)
        return step

    def correct_choice(self, step):
        return Choice.objects.get(question__step=step, is_correct=True)


class CoursePagesTests(LmsTestBase):
    def test_course_list_and_detail_open_for_anonymous(self):
        r = self.client.get(reverse('courses:course_list'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Тестовый курс')
        r = self.client.get(reverse('courses:course_detail', args=[self.course.slug]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Урок 1')
        self.assertContains(r, 'Теория шаг')

    def test_nav_contains_courses(self):
        html = self.client.get(reverse('home')).content.decode()
        self.assertIn(reverse('courses:course_list'), html)
        self.assertIn('Курсы', html)

    def test_theory_lesson_renders_markdown(self):
        r = self.client.get(reverse('courses:lesson', args=[self.course.slug, self.lesson.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '<h1>Заголовок</h1>', html=False)
        self.assertContains(r, 'Войти и сохранить прогресс')

    def test_certificate_page_is_public(self):
        cert = CourseCertificate.objects.create(
            number='LMS-AAAA-BBBB-CCCC', user=self.user, course=self.course, with_honors=True
        )
        r = self.client.get(reverse('course_certificate', args=[cert.number]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, cert.number)
        self.assertContains(r, 'student')
        self.assertContains(r, 'с отличием')


class TheoryProgressTests(LmsTestBase):
    def test_learn_requires_login(self):
        r = self.client.post(reverse('courses:learn_step', args=[self.theory.pk]))
        self.assertEqual(r.status_code, 302)
        self.assertIn('/accounts/login/', r['Location'])
        self.assertFalse(Progress.objects.exists())

    def test_learn_marks_step_and_awards_xp_once(self):
        self.client.force_login(self.user)
        r = self.client.post(reverse('courses:learn_step', args=[self.theory.pk]), follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertTrue(Progress.objects.filter(user=self.user, step=self.theory).exists())
        self.assertEqual(XpEvent.objects.filter(user=self.user, reason='theory', step=self.theory).count(), 1)
        self.assertEqual(XpEvent.objects.get(user=self.user).amount, 5)
        self.client.post(reverse('courses:learn_step', args=[self.theory.pk]))
        self.assertEqual(Progress.objects.filter(user=self.user, step=self.theory).count(), 1)
        self.assertEqual(XpEvent.objects.filter(user=self.user, step=self.theory).count(), 1)

    def test_learning_theory_records_position_and_achievement(self):
        self.client.force_login(self.user)
        self.client.get(reverse('courses:lesson', args=[self.course.slug, self.lesson.pk]))
        self.assertTrue(CoursePosition.objects.filter(user=self.user, course=self.course, step=self.theory).exists())
        self.client.post(reverse('courses:learn_step', args=[self.theory.pk]))
        self.assertTrue(self.user.achievements.filter(achievement__code='first_step').exists())
        self.assertTrue(self.user.activity_days.exists())

    def test_learning_quiz_step_by_hand_is_rejected(self):
        quiz = self.make_quiz(choices=[('Да', True), ('Нет', False)])
        self.client.force_login(self.user)
        self.client.post(reverse('courses:learn_step', args=[quiz.pk]))
        self.assertFalse(Progress.objects.filter(user=self.user, step=quiz).exists())


class QuizCheckTests(LmsTestBase):
    def setUp(self):
        super().setUp()
        self.quiz = self.make_quiz(
            kind='single', choices=[('Верно', True), ('Неверно', False)], explanation='Потому что так'
        )
        self.correct = self.correct_choice(self.quiz)

    def test_quiz_answer_correct(self):
        self.client.force_login(self.user)
        r = self.client.post(
            reverse('courses:check_step', args=[self.quiz.pk]),
            {'choice': [str(self.correct.pk)]}, follow=True,
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Верно!')
        self.assertContains(r, 'Потому что так')
        self.assertTrue(Progress.objects.filter(user=self.user, step=self.quiz).exists())
        self.assertEqual(XpEvent.objects.get(user=self.user, step=self.quiz).amount, 15)
        self.assertContains(r, 'Дальше')

    def test_wrong_answer_keeps_attempts_and_shows_verdict(self):
        self.client.force_login(self.user)
        wrong = Choice.objects.get(question__step=self.quiz, is_correct=False)
        r = self.client.post(
            reverse('courses:check_step', args=[self.quiz.pk]),
            {'choice': [str(wrong.pk)]}, follow=True,
        )
        self.assertContains(r, 'Неверно')
        self.assertContains(r, 'Осталось попыток: 2')
        self.assertEqual(Attempt.objects.filter(user=self.user, step=self.quiz).count(), 1)
        self.assertFalse(Progress.objects.filter(user=self.user, step=self.quiz).exists())

    def test_empty_answer_does_not_spend_attempt(self):
        self.client.force_login(self.user)
        r = self.client.post(reverse('courses:check_step', args=[self.quiz.pk]), {}, follow=True)
        self.assertContains(r, 'выберите один')
        self.assertEqual(Attempt.objects.filter(user=self.user, step=self.quiz).count(), 0)

    def test_attempts_exhausted_reveals_answer(self):
        self.client.force_login(self.user)
        wrong = Choice.objects.get(question__step=self.quiz, is_correct=False)
        for _ in range(3):
            r = self.client.post(
                reverse('courses:check_step', args=[self.quiz.pk]),
                {'choice': [str(wrong.pk)]}, follow=True,
            )
        self.assertContains(r, 'Попытки закончились')
        self.assertContains(r, 'Верно')  # правильный вариант раскрыт
        self.assertEqual(Attempt.objects.filter(user=self.user, step=self.quiz).count(), 3)
        r = self.client.post(
            reverse('courses:check_step', args=[self.quiz.pk]),
            {'choice': [str(self.correct.pk)]}, follow=True,
        )
        self.assertEqual(Attempt.objects.filter(user=self.user, step=self.quiz).count(), 3)
        self.assertFalse(Progress.objects.filter(user=self.user, step=self.quiz).exists())

    def test_multi_choice_requires_all_correct(self):
        quiz = self.make_quiz(
            order=3, kind='multi', title='Мульти',
            choices=[('А', True), ('Б', True), ('В', False)],
        )
        self.client.force_login(self.user)
        right = list(Choice.objects.filter(question__step=quiz, is_correct=True).values_list('pk', flat=True))
        r = self.client.post(reverse('courses:check_step', args=[quiz.pk]), {'choice': [str(right[0])]}, follow=True)
        self.assertContains(r, 'Неверно')
        r = self.client.post(
            reverse('courses:check_step', args=[quiz.pk]),
            {'choice': [str(pk) for pk in right]}, follow=True,
        )
        self.assertContains(r, 'Верно!')
        self.assertTrue(Progress.objects.filter(user=self.user, step=quiz).exists())

    def test_text_answer_is_checked_case_insensitively(self):
        quiz = self.make_quiz(order=3, kind='text', title='Текст', answer_text='42 Теста')
        self.client.force_login(self.user)
        r = self.client.post(
            reverse('courses:check_step', args=[quiz.pk]),
            {'answer_text': '  42 теста  '}, follow=True,
        )
        self.assertContains(r, 'Верно!')

    def test_quiz_requires_login_to_answer(self):
        r = self.client.get(reverse('courses:lesson', args=[self.course.slug, self.lesson.pk]) + '?step=2')
        self.assertContains(r, 'Войдите')
        self.assertIn('/accounts/login/', r.content.decode())
        r = self.client.post(reverse('courses:check_step', args=[self.quiz.pk]), {'choice': [str(self.correct.pk)]})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(Attempt.objects.exists())


class CertificateTests(LmsTestBase):
    def setUp(self):
        super().setUp()
        self.quizzes = [
            self.make_quiz(order=i, title=f'Вопрос {i}', choices=[('Да', True), ('Нет', False)])
            for i in range(2, 7)  # 5 испытаний в курсе
        ]

    def _solve(self, quiz):
        self.client.post(
            reverse('courses:check_step', args=[quiz.pk]),
            {'choice': [str(self.correct_choice(quiz).pk)]}, follow=True,
        )

    def test_certificate_issued_at_80_percent_and_upgraded_to_honors(self):
        self.client.force_login(self.user)
        for quiz in self.quizzes[:4]:
            self._solve(quiz)
        cert = CourseCertificate.objects.get(user=self.user, course=self.course)
        self.assertFalse(cert.with_honors)
        number = cert.number
        self._solve(self.quizzes[4])
        cert.refresh_from_db()
        self.assertTrue(cert.with_honors)
        self.assertEqual(cert.number, number)

    def test_no_certificate_below_threshold(self):
        self.client.force_login(self.user)
        for quiz in self.quizzes[:3]:
            self._solve(quiz)
        self.assertFalse(CourseCertificate.objects.filter(user=self.user, course=self.course).exists())


class PaidAccessTests(LmsTestBase):
    def setUp(self):
        super().setUp()
        self.paid = Course.objects.create(slug='paid-course', title='Платный курс', description='', is_free=False)
        self.paid_module = Module.objects.create(course=self.paid, title='Модуль', order=1)
        self.lesson1 = Lesson.objects.create(module=self.paid_module, title='Пробный урок', order=1)
        self.lesson2 = Lesson.objects.create(module=self.paid_module, title='Закрытый урок', order=2)
        self.step1 = Step.objects.create(lesson=self.lesson1, kind='theory', title='Шаг 1', order=1, body='Текст 1')
        self.step2 = Step.objects.create(lesson=self.lesson2, kind='theory', title='Шаг 2', order=1, body='Текст 2')
        Price.objects.create(kind=Price.Kind.COURSE, course=self.paid, amount=299000)

    def test_first_lesson_is_trial_second_is_locked(self):
        r = self.client.get(reverse('courses:lesson', args=[self.paid.slug, self.lesson1.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Текст 1')
        r = self.client.get(reverse('courses:lesson', args=[self.paid.slug, self.lesson2.pk]))
        self.assertContains(r, 'закрыт')
        self.assertNotContains(r, 'Текст 2')

    def test_locked_progress_is_rejected(self):
        self.client.force_login(self.user)
        self.client.post(reverse('courses:learn_step', args=[self.step2.pk]))
        self.assertFalse(Progress.objects.filter(user=self.user, step=self.step2).exists())

    def test_enrollment_opens_course(self):
        Enrollment.objects.create(user=self.user, course=self.paid)
        self.client.force_login(self.user)
        r = self.client.get(reverse('courses:lesson', args=[self.paid.slug, self.lesson2.pk]))
        self.assertContains(r, 'Текст 2')

    def test_active_subscription_opens_course(self):
        Subscription.objects.create(user=self.user, active_until=timezone.now() + timedelta(days=10))
        self.client.force_login(self.user)
        r = self.client.get(reverse('courses:lesson', args=[self.paid.slug, self.lesson2.pk]))
        self.assertContains(r, 'Текст 2')

    def test_expired_subscription_does_not_open(self):
        Subscription.objects.create(user=self.user, active_until=timezone.now() - timedelta(days=1))
        self.client.force_login(self.user)
        r = self.client.get(reverse('courses:lesson', args=[self.paid.slug, self.lesson2.pk]))
        self.assertContains(r, 'закрыт')


class ReviewTests(LmsTestBase):
    def setUp(self):
        super().setUp()
        self.extra = [self.make_quiz(order=i, title=f'Q{i}', choices=[('Да', True), ('Нет', False)]) for i in (2, 3)]

    def test_review_requires_third_of_course(self):
        self.client.force_login(self.user)
        r = self.client.post(reverse('courses:review_submit', args=[self.course.slug]),
                             {'rating': '5', 'text': 'Отлично'}, follow=True)
        self.assertContains(r, 'треть курса')
        self.assertFalse(CourseReview.objects.exists())

    def test_review_saved_after_threshold_and_updated(self):
        Progress.objects.create(user=self.user, step=self.theory)
        self.client.force_login(self.user)
        r = self.client.post(reverse('courses:review_submit', args=[self.course.slug]),
                             {'rating': '5', 'text': 'Отлично'}, follow=True)
        self.assertContains(r, 'Отзыв сохранён')
        self.assertContains(r, 'Отлично')
        self.assertEqual(CourseReview.objects.get(user=self.user, course=self.course).rating, 5)
        self.client.post(reverse('courses:review_submit', args=[self.course.slug]),
                         {'rating': '4', 'text': 'Хорошо'})
        review = CourseReview.objects.get(user=self.user, course=self.course)
        self.assertEqual(review.rating, 4)
        self.assertEqual(review.text, 'Хорошо')


class MyCoursesTests(LmsTestBase):
    def test_cabinet_requires_login(self):
        r = self.client.get(reverse('lms_me'))
        self.assertEqual(r.status_code, 302)
        self.assertIn('/accounts/login/', r['Location'])

    def test_cabinet_shows_courses_and_gamification(self):
        self.client.force_login(self.user)
        r = self.client.get(reverse('lms_me'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Моё обучение')
        self.assertContains(r, 'Тестовый курс')
        self.assertContains(r, 'Новичок')
