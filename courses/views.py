"""Страницы обучения: каталог курсов, карта курса, урок, проверка ответов, кабинет, сертификат."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import services
from .errors import LmsError
from .models import Course, CourseCertificate, CoursePosition, Lesson, Step


def _lesson_url(course, lesson, step_index):
    return f'{reverse("courses:lesson", args=[course.slug, lesson.pk])}?step={step_index + 1}'


def _ordered_lessons(course):
    return list(
        Lesson.objects.filter(module__course=course)
        .select_related('module')
        .order_by('module__order', 'module__id', 'order', 'id')
    )


def _next_after_step(step):
    """Куда вести после засчитанного шага: следующий шаг урока → следующий урок → курс."""
    steps = list(step.lesson.steps.order_by('order', 'id'))
    ids = [item.pk for item in steps]
    course = step.lesson.module.course
    if step.pk in ids and ids.index(step.pk) + 1 < len(ids):
        return _lesson_url(course, step.lesson, ids.index(step.pk) + 1)
    lessons = _ordered_lessons(course)
    lesson_ids = [item.pk for item in lessons]
    if step.lesson_id in lesson_ids and lesson_ids.index(step.lesson_id) + 1 < len(lesson_ids):
        return reverse('courses:lesson', args=[course.slug, lesson_ids[lesson_ids.index(step.lesson_id) + 1]])
    return course.get_absolute_url()


def _course_card(course, steps, position, certificate, request):
    counts = services.course_counts(steps)
    cont = services.continue_target(services.continue_step(steps, position))
    from billing.access import has_course_access
    from billing.services import active_price, format_money

    price = None
    if not course.is_free:
        p = active_price(course_id=course.pk)
        if p is not None:
            price = format_money(p.amount, p.currency)
    return {
        'course': course,
        'counts': counts,
        'continue': cont,
        'certificate': certificate,
        'price': price,
        'has_access': has_course_access(request.user, course),
        'started': bool(counts['learned']) or position is not None,
    }


def course_list(request):
    courses = list(Course.objects.order_by('id'))
    course_ids = [c.pk for c in courses]
    marks = services.steps_with_marks(request.user, course_ids)
    positions = services.positions_of(request.user)
    certificates = {}
    if request.user.is_authenticated:
        certificates = {
            cert.course_id: cert
            for cert in CourseCertificate.objects.filter(user=request.user, course_id__in=course_ids)
        }
    items = [
        _course_card(course, marks.get(course.pk, []), positions.get(course.pk), certificates.get(course.pk), request)
        for course in courses
    ]
    return render(request, 'courses/course_list.html', {'items': items})


def course_detail(request, slug):
    from billing.access import has_course_access

    course = get_object_or_404(Course, slug=slug)
    modules = list(
        course.modules.order_by('order', 'id').prefetch_related(
            'lessons__steps'
        )
    )
    marks = services.steps_with_marks(request.user, [course.pk]).get(course.pk, [])
    positions = services.positions_of(request.user)
    counts = services.course_counts(marks)
    continue_to = services.continue_target(services.continue_step(marks, positions.get(course.pk)))
    lesson_stats = {row['lesson_id']: row for row in services.lesson_counts(marks)}
    step_marks = {mark.id: mark for mark in marks}
    lessons_view = []
    for module in modules:
        lessons = []
        for lesson in module.lessons.all():
            steps_info = [
                {
                    'step': step,
                    'learned': bool(step_marks.get(step.pk) and step_marks[step.pk].learned),
                    'index': step_marks[step.pk].index if step.pk in step_marks else 0,
                }
                for step in lesson.steps.all()
            ]
            stat = lesson_stats.get(lesson.pk, {'learned_steps': 0, 'total_steps': len(steps_info)})
            lessons.append({
                'lesson': lesson,
                'steps': steps_info,
                'learned': stat['learned_steps'],
                'total': stat['total_steps'],
            })
        lessons_view.append({'module': module, 'lessons': lessons})

    solved_quizzes, total_quizzes = services.quiz_counts_by_course(request.user, [course.pk])[course.pk]
    certificate = None
    if request.user.is_authenticated:
        certificate = CourseCertificate.objects.filter(user=request.user, course=course).first()

    access = has_course_access(request.user, course)
    price = None
    from billing.services import active_price, format_money
    if not course.is_free:
        p = active_price(course_id=course.pk)
        if p is not None:
            price = format_money(p.amount, p.currency)

    from gamification.services import weekly_rating
    rating = None
    try:
        rating = weekly_rating()
    except Exception:  # noqa: BLE001 — рейтинг не должен ронять страницу курса
        rating = None

    context = {
        'course': course,
        'modules': lessons_view,
        'counts': counts,
        'continue': continue_to,
        'lesson_first': _lesson_url(course, modules[0].lessons.all()[0], 0) if modules and modules[0].lessons.all() else None,
        'quizzes': {
            'solved': solved_quizzes,
            'total': total_quizzes,
            'required': services.required_quizzes(total_quizzes),
        },
        'certificate': certificate,
        'reviews': services.reviews_summary(request.user, course),
        'rating': rating,
        'has_access': access,
        'price': price,
        'glossary': course.glossary.all(),
    }
    return render(request, 'courses/course_detail.html', context)


def lesson(request, slug, lesson_id):
    from billing.access import can_open_lesson

    course = get_object_or_404(Course, slug=slug)
    lesson_obj = get_object_or_404(
        Lesson.objects.select_related('module__course'), pk=lesson_id, module__course=course
    )
    if not can_open_lesson(request.user, course, lesson_obj):
        from billing.services import active_price, format_money
        price = None
        p = active_price(course_id=course.pk)
        if p is not None:
            price = format_money(p.amount, p.currency)
        return render(request, 'courses/locked.html', {
            'course': course,
            'lesson': lesson_obj,
            'price': price,
        })

    steps = list(lesson_obj.steps.select_related('question').order_by('order', 'id'))
    idx = 0
    if steps:
        try:
            idx = int(request.GET.get('step', '1')) - 1
        except (TypeError, ValueError):
            idx = 0
        idx = max(0, min(idx, len(steps) - 1))
    step = steps[idx] if steps else None

    if step is not None and request.user.is_authenticated:
        CoursePosition.objects.update_or_create(
            user=request.user, course=course, defaults={'step': step}
        )

    verdict = None
    selected_ids = []
    selected_text = ''
    if step is not None:
        verdict = request.session.pop(f'lms_verdict:{step.pk}', None)
        if verdict is not None:
            selected_ids = request.session.pop(f'lms_answer_ids:{step.pk}', []) or []
            selected_text = request.session.pop(f'lms_answer_text:{step.pk}', '') or ''

    quiz_state = None
    if step is not None and step.kind == Step.Kind.QUIZ:
        quiz_state = services.step_quiz_state(request.user, step)

    progress_rows = []
    if request.user.is_authenticated and steps:
        progress_rows = list(
            services.Progress.objects.filter(user=request.user, step__in=steps).values_list('step_id', flat=True)
        )
    learned_ids = set(progress_rows)
    nav_steps = [
        {
            'step': item,
            'index': number,
            'learned': item.pk in learned_ids,
            'current': number == idx,
        }
        for number, item in enumerate(steps)
    ]

    prev_step = steps[idx - 1] if idx > 0 else None
    next_step = steps[idx + 1] if step is not None and idx + 1 < len(steps) else None
    lessons = _ordered_lessons(course)
    lesson_ids = [item.pk for item in lessons]
    next_lesson = None
    if lesson_obj.pk in lesson_ids and lesson_ids.index(lesson_obj.pk) + 1 < len(lesson_ids):
        next_lesson = lessons[lesson_ids.index(lesson_obj.pk) + 1]

    context = {
        'course': course,
        'lesson': lesson_obj,
        'steps': steps,
        'step': step,
        'step_index': idx,
        'step_number': idx + 1,
        'steps_total': len(steps),
        'prev_step': prev_step,
        'next_step': next_step,
        'next_lesson': next_lesson,
        'next_url': _next_after_step(step) if step is not None and step.pk in learned_ids else None,
        'nav_steps': nav_steps,
        'learned_ids': learned_ids,
        'quiz_state': quiz_state,
        'verdict': verdict,
        'selected_ids': selected_ids,
        'selected_text': selected_text,
        'prev_url': _lesson_url(course, lesson_obj, idx - 1) if idx > 0 else None,
        'next_step_url': _lesson_url(course, lesson_obj, idx + 1) if idx + 1 < len(steps) else None,
        'question': getattr(step, 'question', None) if step is not None else None,
    }

    # обсуждение под шагом (модуль lms_forum подключается, когда приложение установлено)
    if step is not None:
        try:
            from lms_forum import services as forum_services
            sort = request.GET.get('sort', 'new')
            if sort not in ('new', 'old', 'useful'):
                sort = 'new'
            context['forum'] = forum_services.step_discussion(step, request.user, sort=sort)
            context['forum_sort'] = sort
        except Exception:  # noqa: BLE001 — обсуждение не должно ронять урок
            context['forum'] = None
    return render(request, 'courses/lesson.html', context)


def _redirect_to_lesson(request, step, anchor=None):
    lesson_obj = step.lesson
    steps = list(lesson_obj.steps.order_by('order', 'id'))
    ids = [item.pk for item in steps]
    idx = ids.index(step.pk) if step.pk in ids else 0
    url = _lesson_url(lesson_obj.module.course, lesson_obj, idx)
    if anchor:
        url += anchor
    return redirect(url)


@require_POST
@login_required
def check_step(request, step_id):
    step = get_object_or_404(Step.objects.select_related('lesson__module__course'), pk=step_id)
    question = getattr(step, 'question', None)
    selected_ids = []
    selected_text = ''
    if question is None:
        messages.error(request, 'У этого шага нет вопроса')
        return _redirect_to_lesson(request, step)
    if question.kind == question.Kind.TEXT:
        answer = {'text': request.POST.get('answer_text', '')}
        selected_text = answer['text']
    else:
        raw = request.POST.getlist('choice')
        selected_ids = []
        for value in raw:
            try:
                selected_ids.append(int(value))
            except (TypeError, ValueError):
                pass
        answer = {'choiceIds': selected_ids}
    try:
        verdict = services.check_answer(request.user, step, answer)
    except LmsError as exc:
        messages.error(request, exc.message)
        return _redirect_to_lesson(request, step)
    if verdict.get('invalid'):
        messages.error(request, verdict.get('message', 'Проверьте ответ'))
    request.session[f'lms_verdict:{step.pk}'] = verdict
    request.session[f'lms_answer_ids:{step.pk}'] = selected_ids
    request.session[f'lms_answer_text:{step.pk}'] = selected_text
    return _redirect_to_lesson(request, step, '#step')


@require_POST
@login_required
def learn_step(request, step_id):
    step = get_object_or_404(Step.objects.select_related('lesson__module__course'), pk=step_id)
    try:
        _, created = services.mark_learned(request.user, step)
    except LmsError as exc:
        messages.error(request, exc.message)
        return _redirect_to_lesson(request, step)
    if created:
        messages.success(request, 'Шаг засчитан')
    return redirect(_next_after_step(step))


@require_POST
@login_required
def review_submit(request, slug):
    course = get_object_or_404(Course, slug=slug)
    try:
        rating = int(request.POST.get('rating') or 0)
    except (TypeError, ValueError):
        rating = 0
    if not 1 <= rating <= 5:
        messages.error(request, 'Поставьте оценку от 1 до 5')
        return redirect(f'{course.get_absolute_url()}#reviews')
    text = request.POST.get('text', '')[:2000]
    try:
        _, created = services.save_review(request.user, course, rating, text)
    except LmsError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, 'Отзыв сохранён' if created else 'Отзыв обновлён')
    return redirect(f'{course.get_absolute_url()}#reviews')


def certificate(request, number):
    cert = get_object_or_404(
        CourseCertificate.objects.select_related('course', 'user'), number=number
    )
    return render(request, 'courses/certificate.html', {'certificate': cert})


@login_required
def my_courses(request):
    from gamification import services as gamification

    courses = list(Course.objects.order_by('id'))
    course_ids = [c.pk for c in courses]
    marks = services.steps_with_marks(request.user, course_ids)
    positions = services.positions_of(request.user)
    certificates = {
        cert.course_id: cert
        for cert in CourseCertificate.objects.filter(user=request.user, course_id__in=course_ids)
    }
    items = [
        _course_card(course, marks.get(course.pk, []), positions.get(course.pk), certificates.get(course.pk), request)
        for course in courses
    ]
    context = {
        'items': items,
        'gamification': gamification.summary(request.user),
    }
    from billing.models import Subscription
    context['subscription'] = Subscription.objects.filter(user=request.user).first()
    return render(request, 'courses/my_courses.html', context)
