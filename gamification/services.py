"""Опыт, уровни, звания, находки, серии и вылазки."""
from datetime import date, datetime, timedelta, timezone as dt_timezone

from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from courses.models import Course, Progress, Step
from .models import Achievement, ActivityDay, Quest, QuestReward, UserAchievement, XpEvent

XP_THEORY = 5
XP_QUIZ = 15
XP_PER_LEVEL = 100
# День занятий считается по Москве (UTC+3, без перехода на летнее время).
MOSCOW_TZ = dt_timezone(timedelta(hours=3))
# Серия не рвётся, если пропущено не больше недели подряд.
MAX_MISSED_DAYS = 7

RANKS = (
    (1, 'Новичок'),
    (3, 'Практик'),
    (6, 'Тестировщик'),
    (10, 'Инженер'),
    (15, 'Мастер'),
)

GLOBAL_ACHIEVEMENTS = (
    ('first_step', 'Первый шаг', 'Засчитан первый шаг.'),
    ('first_quiz', 'Первый верный ответ', 'Решено первое испытание.'),
    ('ten_steps', 'Десять шагов', 'Засчитано десять шагов.'),
)

QUEST_DEFINITIONS = (
    ('daily_quizzes_3', 'Три испытания за день', 'Решите три испытания за день.', 'daily', 'quizzes', 3, 30),
    ('daily_steps_5', 'Пять шагов за день', 'Пройдите пять шагов за день.', 'daily', 'steps', 5, 20),
    ('weekly_quizzes_10', 'Десять испытаний за неделю', 'Решите десять испытаний за неделю.',
     'weekly', 'quizzes', 10, 100),
)


def display_name(user) -> str:
    """Имя для рейтинга и обсуждений: полное имя, иначе username."""
    full = (user.get_full_name() or '').strip()
    return full or user.get_username()


def level_for(xp: int) -> int:
    return 1 + max(xp, 0) // XP_PER_LEVEL


def rank_for(level: int) -> str:
    title = RANKS[0][1]
    for threshold, name in RANKS:
        if level >= threshold:
            title = name
    return title


def total_xp(user) -> int:
    return XpEvent.objects.filter(user=user).aggregate(total=Coalesce(Sum('amount'), 0))['total']


def award(user, *, amount: int, reason: str, key: str, step=None) -> XpEvent:
    """Начислить опыт один раз на ключ: повторный вызов возвращает прежнее начисление."""
    event, _ = XpEvent.objects.get_or_create(
        user=user, key=key, defaults={'amount': amount, 'reason': reason, 'step': step},
    )
    return event


def award_step_xp(user, step: Step) -> XpEvent:
    """Опыт за засчитанный шаг: теория +5, решённое испытание +15."""
    if step.kind == Step.Kind.QUIZ:
        return award(user, amount=XP_QUIZ, reason=XpEvent.Reason.QUIZ, key=f'quiz:{step.pk}', step=step)
    return award(user, amount=XP_THEORY, reason=XpEvent.Reason.THEORY, key=f'theory:{step.pk}', step=step)


def summary(user) -> dict:
    xp = total_xp(user)
    level = level_for(xp)
    return {
        'xp': xp,
        'level': level,
        'rank': rank_for(level),
        'next_level_xp': level * XP_PER_LEVEL,
        'achievements': achievements_catalog(user),
        'streak': streak_info(user),
        'quests': quests_progress(user),
    }


def _moscow_day(now: datetime | None = None) -> date:
    moment = timezone.now() if now is None else now
    if timezone.is_naive(moment):
        moment = moment.replace(tzinfo=dt_timezone.utc)
    return moment.astimezone(MOSCOW_TZ).date()


def touch_activity(user, *, now: datetime | None = None) -> ActivityDay:
    day = _moscow_day(now)
    activity, _ = ActivityDay.objects.get_or_create(user=user, day=day)
    return activity


def streak_info(user, *, now: datetime | None = None) -> dict:
    """Серия дней занятий: сколько активных дней в цепочке (пропуск до недели не рвёт) и занимались ли сегодня."""
    today = _moscow_day(now)
    days = sorted(
        ActivityDay.objects.filter(user=user, day__lte=today).values_list('day', flat=True), reverse=True
    )
    if not days:
        return {'days': 0, 'active_today': False}
    active_today = days[0] == today
    if (today - days[0]).days - 1 > MAX_MISSED_DAYS:
        return {'days': 0, 'active_today': False}
    count = 1
    previous = days[0]
    for day in days[1:]:
        if (previous - day).days - 1 > MAX_MISSED_DAYS:
            break
        count += 1
        previous = day
    return {'days': count, 'active_today': active_today}


def _sync_global_achievements() -> None:
    for order, (code, title, description) in enumerate(GLOBAL_ACHIEVEMENTS, start=1):
        Achievement.objects.update_or_create(
            code=code,
            defaults={'title': title, 'description': description,
                      'scope': Achievement.Scope.GLOBAL, 'order': order},
        )


def evaluate_achievements(user) -> list[UserAchievement]:
    """Проверить события пользователя и выдать новые находки. Повтор ничего не дублирует."""
    _sync_global_achievements()
    progress = Progress.objects.filter(user=user)
    learned_steps = progress.count()
    solved_quizzes = progress.filter(step__question__isnull=False).count()

    earned: list[UserAchievement] = []

    def grant(achievement: Achievement) -> None:
        row, created = UserAchievement.objects.get_or_create(user=user, achievement=achievement)
        if created:
            earned.append(row)

    for code, condition in (
        ('first_step', learned_steps >= 1),
        ('first_quiz', solved_quizzes >= 1),
        ('ten_steps', learned_steps >= 10),
    ):
        if condition:
            grant(Achievement.objects.get(code=code))

    per_course = progress.values('step__lesson__module__course_id').annotate(learned=Count('step_id'))
    for row in per_course:
        course = Course.objects.get(pk=row['step__lesson__module__course_id'])
        total = Step.objects.filter(lesson__module__course=course).count()
        if total == 0:
            continue
        learned = row['learned']
        if learned * 2 >= total:
            achievement, _ = Achievement.objects.update_or_create(
                code=f'course_half:{course.pk}',
                defaults={
                    'title': f'Половина курса «{course.title}»',
                    'description': f'Пройдена половина шагов курса «{course.title}».',
                    'scope': Achievement.Scope.COURSE,
                    'order': 100,
                },
            )
            grant(achievement)
        if learned >= total:
            achievement, _ = Achievement.objects.update_or_create(
                code=f'course_complete:{course.pk}',
                defaults={
                    'title': f'Курс «{course.title}» пройден',
                    'description': f'Пройдены все шаги курса «{course.title}».',
                    'scope': Achievement.Scope.COURSE,
                    'order': 101,
                },
            )
            grant(achievement)
    return earned


def achievements_catalog(user) -> list[dict]:
    """Все общие находки и заработанные курсовые — с пометкой, получена ли каждая."""
    _sync_global_achievements()
    earned_at = {}
    if user.is_authenticated:
        earned_at = dict(UserAchievement.objects.filter(user=user).values_list('achievement_id', 'earned_at'))
    catalog = Achievement.objects.filter(Q(scope=Achievement.Scope.GLOBAL) | Q(id__in=earned_at)).order_by(
        'order', 'id'
    )
    return [
        {
            'code': achievement.code,
            'title': achievement.title,
            'description': achievement.description,
            'earned': achievement.id in earned_at,
            'earned_at': earned_at.get(achievement.id),
        }
        for achievement in catalog
    ]


def _moscow_moment(now: datetime | None) -> datetime:
    moment = timezone.now() if now is None else now
    if timezone.is_naive(moment):
        moment = moment.replace(tzinfo=dt_timezone.utc)
    return moment.astimezone(MOSCOW_TZ)


def quest_period(period: str, now: datetime | None = None) -> tuple[datetime, datetime, str]:
    """Границы периода вылазки по Москве: [начало, конец) и ключ периода."""
    local = _moscow_moment(now)
    day = local.date()
    if period == Quest.Period.WEEKLY:
        monday = day - timedelta(days=day.weekday())
        start = datetime(monday.year, monday.month, monday.day, tzinfo=MOSCOW_TZ)
        iso = monday.isocalendar()
        return start, start + timedelta(days=7), f'{iso[0]}-W{iso[1]:02d}'
    start = datetime(day.year, day.month, day.day, tzinfo=MOSCOW_TZ)
    return start, start + timedelta(days=1), day.isoformat()


def _sync_quests() -> None:
    for order, (code, title, description, period, metric, target, xp_reward) in enumerate(QUEST_DEFINITIONS, start=1):
        Quest.objects.update_or_create(
            code=code,
            defaults={
                'title': title, 'description': description, 'period': period,
                'metric': metric, 'target': target, 'xp_reward': xp_reward, 'order': order,
            },
        )


def _quest_progress_count(user, metric: str, start: datetime, end: datetime) -> int:
    progress = Progress.objects.filter(user=user, learned_at__gte=start, learned_at__lt=end)
    if metric == Quest.Metric.QUIZZES:
        progress = progress.filter(step__question__isnull=False)
    return progress.count()


def evaluate_quests(user, *, now: datetime | None = None) -> list[QuestReward]:
    """Выдать награды за выполненные вылазки текущего периода; повтор ничего не начисляет."""
    _sync_quests()
    moment = timezone.now() if now is None else now
    earned: list[QuestReward] = []
    for quest in Quest.objects.order_by('order', 'id'):
        start, end, key = quest_period(quest.period, moment)
        if _quest_progress_count(user, quest.metric, start, end) < quest.target:
            continue
        reward, created = QuestReward.objects.get_or_create(user=user, quest=quest, period_key=key)
        if created:
            award(user, amount=quest.xp_reward, reason=XpEvent.Reason.QUEST, key=f'quest:{quest.code}:{key}')
            earned.append(reward)
    return earned


def quests_progress(user, *, now: datetime | None = None) -> list[dict]:
    _sync_quests()
    moment = timezone.now() if now is None else now
    result = []
    for quest in Quest.objects.order_by('order', 'id'):
        start, end, key = quest_period(quest.period, moment)
        progress = min(_quest_progress_count(user, quest.metric, start, end), quest.target)
        done = QuestReward.objects.filter(user=user, quest=quest, period_key=key).exists()
        result.append({
            'code': quest.code, 'title': quest.title, 'description': quest.description,
            'period': quest.period, 'target': quest.target, 'progress': progress,
            'reward_xp': quest.xp_reward, 'done': done,
        })
    return result


def weekly_rating(*, now: datetime | None = None, limit: int = 10) -> dict:
    """Недельный рейтинг по опыту: сумма начислений за текущую ISO-неделю (Москва)."""
    from django.contrib.auth import get_user_model

    start, end, _ = quest_period(Quest.Period.WEEKLY, now)
    rows = list(
        XpEvent.objects.filter(created_at__gte=start, created_at__lt=end)
        .values('user_id')
        .annotate(xp=Sum('amount'))
        .order_by('-xp', 'user_id')[:limit]
    )
    users = {u.pk: u for u in get_user_model().objects.filter(pk__in=[row['user_id'] for row in rows])}
    return {
        'week_start': start.date().isoformat(),
        'items': [
            {'rank': index + 1, 'name': display_name(users[row['user_id']]), 'xp': row['xp']}
            for index, row in enumerate(rows)
        ],
    }
