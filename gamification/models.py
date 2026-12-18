"""Геймификация: опыт, находки, дни занятий, вылазки."""
from django.conf import settings
from django.db import models
from django.utils import timezone

from courses.models import Step


class XpEvent(models.Model):
    """Начисление опыта: сколько, за что и когда. Ключ не даёт начислить одно и то же дважды."""

    class Reason(models.TextChoices):
        THEORY = 'theory', 'шаг теории'
        QUIZ = 'quiz', 'испытание'
        QUEST = 'quest', 'вылазка'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='xp_events', verbose_name='пользователь'
    )
    amount = models.PositiveSmallIntegerField('опыт')
    reason = models.CharField('за что', max_length=16, choices=Reason.choices)
    step = models.ForeignKey(Step, on_delete=models.SET_NULL, null=True, blank=True, related_name='+', verbose_name='шаг')
    key = models.CharField(
        'ключ начисления', max_length=100, help_text='Одно начисление на пользователя: шаг, вылазка за период'
    )
    created_at = models.DateTimeField('начислено', default=timezone.now)

    class Meta:
        verbose_name = 'начисление опыта'
        verbose_name_plural = 'начисления опыта'
        ordering = ('-created_at', '-id')
        constraints = [
            models.UniqueConstraint(fields=('user', 'key'), name='gamification_xp_unique_user_key'),
        ]
        indexes = [
            models.Index(fields=('user', 'created_at'), name='gamification_xp_user_created'),
        ]

    def __str__(self):
        return f'{self.user} +{self.amount} ({self.reason})'


class Achievement(models.Model):
    """Находка из каталога: общая для всех или привязанная к курсу (код с id курса)."""

    class Scope(models.TextChoices):
        GLOBAL = 'global', 'общая'
        COURSE = 'course', 'за курс'

    code = models.CharField('код', max_length=60, unique=True)
    title = models.CharField('название', max_length=120)
    description = models.CharField('описание', max_length=200)
    scope = models.CharField('область', max_length=10, choices=Scope.choices, default=Scope.GLOBAL)
    order = models.PositiveSmallIntegerField('порядок', default=0)

    class Meta:
        verbose_name = 'находка'
        verbose_name_plural = 'находки'
        ordering = ('order', 'id')

    def __str__(self):
        return self.title


class UserAchievement(models.Model):
    """Полученная находка: одна запись на пользователя и находку."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='achievements', verbose_name='пользователь'
    )
    achievement = models.ForeignKey(
        Achievement, on_delete=models.CASCADE, related_name='owners', verbose_name='находка'
    )
    earned_at = models.DateTimeField('получена', default=timezone.now)

    class Meta:
        verbose_name = 'полученная находка'
        verbose_name_plural = 'полученные находки'
        ordering = ('-earned_at', '-id')
        constraints = [
            models.UniqueConstraint(fields=('user', 'achievement'), name='gamification_achievement_unique_user'),
        ]

    def __str__(self):
        return f'{self.user} · {self.achievement}'


class ActivityDay(models.Model):
    """День занятий пользователя (по Москве): из таких дней складывается серия."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='activity_days', verbose_name='пользователь'
    )
    day = models.DateField('день')

    class Meta:
        verbose_name = 'день занятий'
        verbose_name_plural = 'дни занятий'
        ordering = ('-day',)
        constraints = [
            models.UniqueConstraint(fields=('user', 'day'), name='gamification_activity_unique_user_day'),
        ]

    def __str__(self):
        return f'{self.user} · {self.day}'


class Quest(models.Model):
    """Вылазка из каталога: дневная или недельная цель с наградой опытом."""

    class Period(models.TextChoices):
        DAILY = 'daily', 'день'
        WEEKLY = 'weekly', 'неделя'

    class Metric(models.TextChoices):
        QUIZZES = 'quizzes', 'решённые испытания'
        STEPS = 'steps', 'засчитанные шаги'

    code = models.CharField('код', max_length=60, unique=True)
    title = models.CharField('название', max_length=120)
    description = models.CharField('описание', max_length=200)
    period = models.CharField('период', max_length=10, choices=Period.choices)
    metric = models.CharField('что считаем', max_length=10, choices=Metric.choices)
    target = models.PositiveSmallIntegerField('цель')
    xp_reward = models.PositiveSmallIntegerField('награда, опыт')
    order = models.PositiveSmallIntegerField('порядок', default=0)

    class Meta:
        verbose_name = 'вылазка'
        verbose_name_plural = 'вылазки'
        ordering = ('order', 'id')

    def __str__(self):
        return self.title


class QuestReward(models.Model):
    """Награда за вылазку за период: одна запись на пользователя, вылазку и период."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='quest_rewards', verbose_name='пользователь'
    )
    quest = models.ForeignKey(Quest, on_delete=models.CASCADE, related_name='rewards', verbose_name='вылазка')
    period_key = models.CharField('период', max_length=20)
    created_at = models.DateTimeField('получена', default=timezone.now)

    class Meta:
        verbose_name = 'награда за вылазку'
        verbose_name_plural = 'награды за вылазки'
        ordering = ('-created_at', '-id')
        constraints = [
            models.UniqueConstraint(
                fields=('user', 'quest', 'period_key'), name='gamification_quest_unique_period'
            ),
        ]

    def __str__(self):
        return f'{self.user} · {self.quest} · {self.period_key}'
