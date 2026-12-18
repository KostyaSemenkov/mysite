"""Тесты обсуждения под шагами: посты, ответы, полезность, жалобы, скрытие автора, инбокс."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from billing.models import Price
from courses.models import Course, Lesson, Module, Step
from lms_forum.models import HiddenAuthor, Notification, Post, Reply, Report, UsefulVote


class ForumTestBase(TestCase):
    def setUp(self):
        self.author = get_user_model().objects.create_user('author', password='Strong-pass-123')
        self.reader = get_user_model().objects.create_user('reader', password='Strong-pass-123')
        self.course = Course.objects.create(slug='c', title='Курс', is_free=True)
        module = Module.objects.create(course=self.course, title='М', order=1)
        self.lesson = Lesson.objects.create(module=module, title='У', order=1)
        self.step = Step.objects.create(lesson=self.lesson, kind='theory', title='Шаг', order=1, body='Текст')
        self.lesson_url = reverse('courses:lesson', args=[self.course.slug, self.lesson.pk]) + '?step=1'
        self.step_url = reverse('courses:lesson', args=[self.course.slug, self.lesson.pk]) + '?step=1'


class ForumTests(ForumTestBase):
    def test_post_requires_login(self):
        r = self.client.post(reverse('lms_forum:post_create', args=[self.step.pk]), {'text': 'Привет'})
        self.assertEqual(r.status_code, 302)
        self.assertIn('/accounts/login/', r['Location'])
        self.assertFalse(Post.objects.exists())

    def test_create_post_and_see_on_lesson(self):
        self.client.force_login(self.author)
        r = self.client.post(
            reverse('lms_forum:post_create', args=[self.step.pk]), {'text': 'Первый комментарий'}, follow=True
        )
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Первый комментарий')
        post = Post.objects.get(step=self.step, author=self.author)
        self.assertEqual(post.text, 'Первый комментарий')

    def test_empty_post_rejected(self):
        self.client.force_login(self.author)
        self.client.post(reverse('lms_forum:post_create', args=[self.step.pk]), {'text': '   '})
        self.assertFalse(Post.objects.exists())

    def test_reply_creates_notification_and_inbox_shows_it(self):
        post = Post.objects.create(step=self.step, author=self.author, text='Вопрос')
        self.client.force_login(self.reader)
        self.client.post(reverse('lms_forum:reply_create', args=[post.pk]), {'text': 'Ответ'})
        reply = Reply.objects.get(post=post, author=self.reader)
        self.assertEqual(reply.text, 'Ответ')
        note = Notification.objects.get(user=self.author, actor=self.reader, reply=reply)
        self.assertIsNone(note.read_at)

        self.client.force_login(self.author)
        r = self.client.get(reverse('lms_inbox'))
        self.assertContains(r, 'Ответ')
        self.assertContains(r, 'непрочитанных: 1')
        self.client.post(reverse('lms_inbox_read'))
        self.assertIsNotNone(Notification.objects.get(pk=note.pk).read_at)

    def test_own_reply_does_not_notify(self):
        post = Post.objects.create(step=self.step, author=self.author, text='Вопрос')
        self.client.force_login(self.author)
        self.client.post(reverse('lms_forum:reply_create', args=[post.pk]), {'text': 'Уточнение'})
        self.assertFalse(Notification.objects.exists())

    def test_useful_vote_toggles(self):
        post = Post.objects.create(step=self.step, author=self.author, text='Пост')
        self.client.force_login(self.reader)
        self.client.post(reverse('lms_forum:post_useful', args=[post.pk]))
        self.assertTrue(UsefulVote.objects.filter(user=self.reader, post=post).exists())
        r = self.client.get(self.step_url)
        self.assertContains(r, 'Полезно ✓ · 1')
        self.client.post(reverse('lms_forum:post_useful', args=[post.pk]))
        self.assertFalse(UsefulVote.objects.filter(user=self.reader, post=post).exists())

    def test_edit_and_delete_only_own_post(self):
        post = Post.objects.create(step=self.step, author=self.author, text='Старый')
        self.client.force_login(self.reader)
        self.client.post(reverse('lms_forum:post_edit', args=[post.pk]), {'text': 'Чужое'})
        self.client.post(reverse('lms_forum:post_delete', args=[post.pk]))
        post.refresh_from_db()
        self.assertEqual(post.text, 'Старый')

        self.client.force_login(self.author)
        self.client.post(reverse('lms_forum:post_edit', args=[post.pk]), {'text': 'Новый'})
        post.refresh_from_db()
        self.assertEqual(post.text, 'Новый')
        self.assertIsNotNone(post.edited_at)
        self.client.post(reverse('lms_forum:post_delete', args=[post.pk]))
        self.assertFalse(Post.objects.filter(pk=post.pk).exists())

    def test_report_is_unique_per_user(self):
        post = Post.objects.create(step=self.step, author=self.author, text='Спорный')
        self.client.force_login(self.reader)
        self.client.post(reverse('lms_forum:post_report', args=[post.pk]), {'reason': 'Спам'})
        self.client.post(reverse('lms_forum:post_report', args=[post.pk]), {'reason': 'Спам ещё раз'})
        self.assertEqual(Report.objects.filter(user=self.reader, post=post).count(), 1)

    def test_hide_author_hides_posts_and_replies(self):
        post = Post.objects.create(step=self.step, author=self.author, text='Видимый пост')
        Reply.objects.create(post=post, author=self.author, text='Скрытый ответ')
        self.client.force_login(self.reader)
        self.client.post(reverse('lms_forum:post_hide_author', args=[post.pk]))
        self.assertTrue(HiddenAuthor.objects.filter(user=self.reader, author=self.author).exists())
        r = self.client.get(self.step_url)
        self.assertNotContains(r, 'Видимый пост')
        self.assertNotContains(r, 'Скрытый ответ')
        # автор по-прежнему видит свой пост
        self.client.force_login(self.author)
        self.assertContains(self.client.get(self.step_url), 'Видимый пост')

    def test_cannot_hide_self(self):
        post = Post.objects.create(step=self.step, author=self.author, text='Свой')
        self.client.force_login(self.author)
        self.client.post(reverse('lms_forum:post_hide_author', args=[post.pk]))
        self.assertFalse(HiddenAuthor.objects.exists())

    def test_locked_step_does_not_accept_posts(self):
        paid = Course.objects.create(slug='paid', title='Платный', is_free=False)
        Price.objects.create(kind=Price.Kind.COURSE, course=paid, amount=100000)
        module = Module.objects.create(course=paid, title='М', order=1)
        Lesson.objects.create(module=module, title='Пробный', order=1)
        locked_lesson = Lesson.objects.create(module=module, title='Закрытый', order=2)
        locked_step = Step.objects.create(lesson=locked_lesson, kind='theory', title='Шаг', order=1, body='Т')
        self.client.force_login(self.author)
        self.client.post(reverse('lms_forum:post_create', args=[locked_step.pk]), {'text': 'Нельзя'})
        self.assertFalse(Post.objects.filter(step=locked_step).exists())
