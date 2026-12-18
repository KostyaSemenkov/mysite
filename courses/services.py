"""Бизнес-логика обучения: проверка ответов, прогресс, сертификаты, отзывы."""
import secrets
from typing import NamedTuple

from django.db import transaction
from django.db.models import BooleanField, Count, Exists, OuterRef, Value
from django.utils import timezone

from .errors import LmsError
from .models import (
    Attempt, Choice, Course, CourseCertificate, CoursePosition, CourseReview, Progress, Question, Step,
)

MAX_ATTEMPTS = 3
PASS_PERCENT = 80
HONORS_PERCENT = 95

# Место шага в курсе. Порядок всегда задаём явно: с аннотациями сортировка из Meta.ordering не действует.
STEP_ORDER = ('lesson__module__order', 'lesson__module__id', 'lesson__order', 'lesson__id', 'order', 'id')

ANSWER_SHAPE = 'Ответ — либо варианты, либо текст'
EXPECT_TEXT = 'Этот вопрос ждёт текстовый ответ'
EXPECT_CHOICES = 'Ответьте, выбрав варианты'
CHOOSE_ONE = 'В этом вопросе один правильный вариант — выберите один'
CHOOSE_AT_LEAST_ONE = 'Выберите хотя бы один вариант'
UNKNOWN_CHOICES = 'Среди выбранных есть варианты не из этого вопроса'
TEXT_EMPTY = 'Введите ответ'
QUIZ_BY_HAND = 'Испытание засчитывается после правильного ответа — отмечать его вручную не нужно'
THEORY_NOT_CHECKED = 'Этот шаг — теория, здесь нечего проверять'
ALREADY_SOLVED = 'Испытание уже пройдено'
ATTEMPTS_EXHAUSTED = 'Попытки закончились'


# ── Проверка ответов на испытания ──────────────────────────────────────────

def same_text(answer: str, reference: str) -> bool:
    """Текстовый ответ: без учёта регистра и пробелов по краям, остальное — точное совпадение."""
    return answer.strip().casefold() == reference.strip().casefold()


def is_correct(question: Question, answer: dict) -> bool:
    if question.kind == Question.Kind.TEXT:
        return same_text(answer['text'], question.answer_text)
    chosen = set(answer['choiceIds'])
    return chosen == set(question.choices.filter(is_correct=True).values_list('pk', flat=True))


def answer_for(question: Question, answer: dict) -> dict:
    """Проверяет форму ответа и приводит к виду для истории: {choiceIds: […]}, без повторов."""
    wants_text = question.kind == Question.Kind.TEXT
    if wants_text != ('text' in answer):
        message = EXPECT_TEXT if wants_text else EXPECT_CHOICES
        raise LmsError(message, code='invalid')
    if wants_text:
        if not answer['text'].strip():
            raise LmsError(TEXT_EMPTY, code='invalid')
        return {'text': answer['text']}
    chosen = sorted(set(answer['choiceIds']))
    if not chosen:
        message = CHOOSE_ONE if question.kind == Question.Kind.SINGLE else CHOOSE_AT_LEAST_ONE
        raise LmsError(message, code='invalid')
    known = set(question.choices.values_list('pk', flat=True))
    if set(chosen) - known:
        raise LmsError(UNKNOWN_CHOICES, code='invalid')
    if question.kind == Question.Kind.SINGLE and len(chosen) != 1:
        raise LmsError(CHOOSE_ONE, code='invalid')
    return {'choiceIds': chosen}


def quiz_state(question: Question, *, solved: bool, attempts_left: int) -> dict:
    """Как выглядит испытание для читателя: решено ли, сколько попыток осталось и что открыто."""
    reveal = solved or attempts_left == 0
    is_text = question.kind == Question.Kind.TEXT
    return {
        'solved': solved,
        'attempts_left': attempts_left,
        'explanation': question.explanation,
        'correct_choice_ids': None
        if is_text or not reveal
        else list(question.choices.filter(is_correct=True).order_by('order', 'id').values_list('pk', flat=True)),
        'answer_text': question.answer_text.strip() if is_text and reveal else None,
    }


def step_quiz_state(user, step) -> dict | None:
    """Состояние испытания шага для пользователя (None — шаг не испытание)."""
    question = getattr(step, 'question', None)
    if question is None:
        return None
    solved = bool(user.is_authenticated and Progress.objects.filter(user=user, step=step).exists())
    used = Attempt.objects.filter(user=user, step=step).count() if user.is_authenticated else 0
    return quiz_state(question, solved=solved, attempts_left=max(MAX_ATTEMPTS - used, 0))


def check_answer(user, step: Step, answer: dict) -> dict:
    """Проверить ответ на испытание. Возвращает вердикт; ошибки формы — invalid (попытка не тратится)."""
    from billing.access import require_step_access

    if step.kind != Step.Kind.QUIZ:
        raise LmsError(THEORY_NOT_CHECKED)
    question = Question.objects.prefetch_related('choices').filter(step=step).first()
    if question is None:
        raise LmsError('У этого шага нет вопроса')
    require_step_access(user, step)
    try:
        normalized = answer_for(question, answer)
    except LmsError as exc:
        return {'invalid': True, 'message': exc.message}

    with transaction.atomic():
        # Замок на шаге: одновременные ответы (двойной щелчок, две вкладки) считаются по очереди.
        Step.objects.select_for_update().get(pk=step.pk)
        used = Attempt.objects.filter(user=user, step=step).count()
        left = MAX_ATTEMPTS - used
        solved = Progress.objects.filter(user=user, step=step).exists()
        if solved:
            state = quiz_state(question, solved=True, attempts_left=left)
            return {'invalid': False, 'correct': False, 'already_solved': True, 'message': ALREADY_SOLVED, **state}
        if left <= 0:
            state = quiz_state(question, solved=False, attempts_left=0)
            return {'invalid': False, 'correct': False, 'exhausted': True, 'message': ATTEMPTS_EXHAUSTED, **state}
        correct = is_correct(question, normalized)
        Attempt.objects.create(user=user, step=step, answer=normalized, is_correct=correct)
        if correct:
            Progress.objects.get_or_create(user=user, step=step)
            # Порог курса мог быть взят этим ответом — сертификат выдаётся в той же транзакции.
            issue_if_earned(user, step.lesson.module.course_id)
            after_step_learned(user, step)
    state = quiz_state(question, solved=correct, attempts_left=left - 1)
    return {'invalid': False, 'correct': correct, **state}


# ── Прогресс ───────────────────────────────────────────────────────────────

class StepMark(NamedTuple):
    id: int
    learned: bool
    lesson_id: int
    index: int


def steps_with_marks(user, course_ids):
    """{id курса: [StepMark, …]} — шаги в порядке курса; для анонима все learned=False."""
    steps = Step.objects.filter(lesson__module__course_id__in=course_ids)
    if user.is_authenticated:
        steps = steps.annotate(learned=Exists(Progress.objects.filter(user=user, step=OuterRef('pk'))))
    else:
        steps = steps.annotate(learned=Value(False, output_field=BooleanField()))
    rows = (
        steps.order_by(*STEP_ORDER)
        .values_list('lesson__module__course_id', 'pk', 'learned', 'lesson_id')
    )
    marks = {}
    seen = {}
    for course_id, step_id, learned, lesson_id in rows:
        index = seen.get(lesson_id, 0)
        seen[lesson_id] = index + 1
        marks.setdefault(course_id, []).append(StepMark(step_id, learned, lesson_id, index))
    return marks


def positions_of(user):
    """{id курса: id шага, на котором пользователь остановился}."""
    if not user.is_authenticated:
        return {}
    return dict(CoursePosition.objects.filter(user=user).values_list('course_id', 'step_id'))


def continue_step(steps, position_id):
    """Шаг, на котором остановились; иначе первый незасчитанный после него; всё пройдено → None."""
    if not steps:
        return None
    ids = [step.id for step in steps]
    start = ids.index(position_id) if position_id in ids else 0
    ordered = steps[start:] + steps[:start]
    return next((step for step in ordered if not step.learned), None)


def continue_target(step):
    if step is None:
        return None
    return {'step_id': step.id, 'lesson_id': step.lesson_id, 'step_index': step.index}


def lesson_counts(steps):
    """[{lesson_id, learned_steps, total_steps}, …] — уроки в порядке курса."""
    counts = {}
    for step in steps:
        learned, total = counts.get(step.lesson_id, (0, 0))
        counts[step.lesson_id] = (learned + step.learned, total + 1)
    return [
        {'lesson_id': lesson_id, 'learned_steps': learned, 'total_steps': total}
        for lesson_id, (learned, total) in counts.items()
    ]


def percent(learned, total):
    return round(learned * 100 / total) if total else 0


def course_counts(steps):
    learned = sum(1 for step in steps if step.learned)
    return {'learned': learned, 'total': len(steps), 'percent': percent(learned, len(steps))}


def mark_learned(user, step: Step):
    """Засчитать шаг-теорию (идемпотентно) и начислить награды, если это впервые."""
    require_step_access_safe(user, step)
    if step.kind != Step.Kind.THEORY:
        raise LmsError(QUIZ_BY_HAND)
    progress, created = Progress.objects.get_or_create(user=user, step=step)
    if created:
        after_step_learned(user, step)
    return progress, created


def require_step_access_safe(user, step):
    from billing.access import require_step_access
    require_step_access(user, step)


def after_step_learned(user, step):
    """Хуки после первого засчитанного шага: опыт, находки, серия, вылазки."""
    from gamification import services as gamification

    gamification.award_step_xp(user, step)
    gamification.evaluate_achievements(user)
    gamification.touch_activity(user)
    gamification.evaluate_quests(user)


# ── Сертификаты ────────────────────────────────────────────────────────────

def required_quizzes(total: int, percent_value: int = PASS_PERCENT) -> int:
    return (percent_value * total + 99) // 100


def passes(solved: int, total: int, percent_value: int) -> bool:
    return total > 0 and solved * 100 >= percent_value * total


def quiz_counts_by_course(user, course_ids) -> dict:
    """{id курса: (решено испытаний, всего испытаний)}."""
    totals = dict(
        Question.objects.filter(step__lesson__module__course_id__in=course_ids)
        .values_list('step__lesson__module__course_id')
        .annotate(total=Count('id'))
    )
    solved = {}
    if user.is_authenticated:
        solved = dict(
            Progress.objects.filter(
                user=user,
                step__question__isnull=False,
                step__lesson__module__course_id__in=course_ids,
            )
            .values_list('step__lesson__module__course_id')
            .annotate(solved=Count('step_id'))
        )
    return {course_id: (solved.get(course_id, 0), totals.get(course_id, 0)) for course_id in course_ids}


def _new_number() -> str:
    raw = secrets.token_hex(6).upper()
    return f'LMS-{raw[:4]}-{raw[4:8]}-{raw[8:12]}'


def issue_if_earned(user, course_id):
    """Выдаёт сертификат при 80 % испытаний (с отличием — от 95 %); идемпотентно."""
    solved, total = quiz_counts_by_course(user, [course_id])[course_id]
    if not passes(solved, total, PASS_PERCENT):
        return None
    honors = passes(solved, total, HONORS_PERCENT)
    certificate, created = CourseCertificate.objects.get_or_create(
        user=user, course_id=course_id, defaults={'number': _new_number(), 'with_honors': honors}
    )
    if not created and honors and not certificate.with_honors:
        certificate.with_honors = True
        certificate.save(update_fields=('with_honors',))
    return certificate


# ── Отзывы ─────────────────────────────────────────────────────────────────

REVIEW_TOO_EARLY = 'Отзыв можно оставить после того, как пройдёте треть курса'
DENOMINATOR = 3


def review_eligibility(user, course):
    total = Step.objects.filter(lesson__module__course=course).count()
    if total == 0 or not user.is_authenticated:
        return False, 0, total
    learned = Progress.objects.filter(user=user, step__lesson__module__course=course).count()
    return learned * DENOMINATOR >= total, learned, total


def reviews_summary(user, course):
    reviews = list(
        CourseReview.objects.filter(course=course).select_related('user').order_by('-updated_at', '-id')
    )
    count = len(reviews)
    average = round(sum(review.rating for review in reviews) / count, 2) if count else None
    distribution = {score: 0 for score in range(1, 6)}
    for review in reviews:
        distribution[review.rating] += 1
    can_review, _, _ = review_eligibility(user, course)
    my_review = next((review for review in reviews if user.is_authenticated and review.user_id == user.pk), None)
    return {
        'average': average,
        'count': count,
        'distribution': distribution,
        'items': reviews,
        'can_review': can_review,
        'my_review': my_review,
    }


def save_review(user, course, rating: int, text: str):
    allowed, _, _ = review_eligibility(user, course)
    if not allowed:
        raise LmsError(REVIEW_TOO_EARLY, code='review_too_early')
    review, created = CourseReview.objects.update_or_create(
        course=course, user=user, defaults={'rating': rating, 'text': text.strip()}
    )
    return review, created
