"""Тесты геймификации: уровни, опыт, серия дней, вылазки, рейтинг и страница наград."""
from datetime import datetime, timedelta, timezone as dt_timezone

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from courses.models import Course, Lesson, Module, Progress, Question, Step
from gamification import services
from gamification.models import Achievement, QuestReward, UserAchievement, XpEvent


class GamificationUnitTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('gamer', password='Strong-pass-123')
        self.other = get_user_model().objects.create_user('other', password='Strong-pass-123')

    def test_level_and_rank(self):
        self.assertEqual(services.level_for(0), 1)
        self.assertEqual(services.level_for(99), 1)
        self.assertEqual(services.level_for(100), 2)
        self.assertEqual(services.rank_for(1), 'Новичок')
        self.assertEqual(services.rank_for(3), 'Практик')
        self.assertEqual(services.rank_for(15), 'Мастер')

    def test_award_xp_is_idempotent(self):
        first = services.award(self.user, amount=15, reason='quiz', key='quiz:1')
        second = services.award(self.user, amount=15, reason='quiz', key='quiz:1')
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(services.total_xp(self.user), 15)

    def test_streak_continues_with_week_gap_and_resets_after_long_gap(self):
        now = datetime(2026, 12, 19, 12, 0, tzinfo=dt_timezone.utc)
        services.touch_activity(self.user, now=now - timedelta(days=10))
        services.touch_activity(self.user, now=now - timedelta(days=5))
        services.touch_activity(self.user, now=now)
        info = services.streak_info(self.user, now=now)
        self.assertEqual(info['days'], 3)
        self.assertTrue(info['active_today'])
        self.assertEqual(services.streak_info(self.user, now=now + timedelta(days=9))['days'], 0)

    def test_weekly_rating_counts_week_xp(self):
        moment = datetime(2026, 12, 19, 12, 0, tzinfo=dt_timezone.utc)
        XpEvent.objects.create(user=self.user, amount=40, reason='theory', key='a', created_at=moment)
        XpEvent.objects.create(user=self.other, amount=10, reason='theory', key='b', created_at=moment)
        rating = services.weekly_rating(now=moment)
        self.assertEqual(rating['items'][0]['name'], 'gamer')
        self.assertEqual(rating['items'][0]['xp'], 40)
        self.assertEqual(rating['items'][1]['xp'], 10)


class GamificationFlowTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('gamer', password='Strong-pass-123')
        self.course = Course.objects.create(slug='c', title='Курс', is_free=True)
        module = Module.objects.create(course=self.course, title='М', order=1)
        lesson = Lesson.objects.create(module=module, title='У', order=1)
        self.quizzes = [Step.objects.create(lesson=lesson, kind='quiz', title=f'Q{i}', order=i) for i in range(1, 4)]
        for step in self.quizzes:
            Question.objects.create(step=step, kind='single', text=step.title)
        self.moment = datetime(2026, 12, 19, 12, 0, tzinfo=dt_timezone.utc)

    def test_quest_awarded_once_per_period(self):
        for step in self.quizzes:
            Progress.objects.create(user=self.user, step=step, learned_at=self.moment)
        rewards = services.evaluate_quests(self.user, now=self.moment)
        self.assertEqual(len(rewards), 1)
        self.assertEqual(rewards[0].quest.code, 'daily_quizzes_3')
        self.assertEqual(QuestReward.objects.filter(user=self.user).count(), 1)
        self.assertEqual(services.total_xp(self.user), 30)
        again = services.evaluate_quests(self.user, now=self.moment)
        self.assertEqual(again, [])
        self.assertEqual(services.total_xp(self.user), 30)

    def test_achievements_granted(self):
        Progress.objects.create(user=self.user, step=self.quizzes[0], learned_at=self.moment)
        earned = services.evaluate_achievements(self.user)
        codes = {row.achievement.code for row in earned}
        self.assertIn('first_step', codes)
        self.assertTrue(Achievement.objects.filter(code='first_step').exists())
        self.assertTrue(UserAchievement.objects.filter(user=self.user, achievement__code='first_step').exists())
        self.assertEqual(services.evaluate_achievements(self.user), [])

    def test_rewards_page_requires_login_and_renders(self):
        r = self.client.get(reverse('gamification:rewards'))
        self.assertEqual(r.status_code, 302)
        self.client.force_login(self.user)
        r = self.client.get(reverse('gamification:rewards'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Награды')
        self.assertContains(r, 'Первый шаг')
        self.assertContains(r, 'Три испытания за день')
